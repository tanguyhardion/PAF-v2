import html
import os
import json
import logging
import markdown as md_parser
from datetime import datetime
from email.utils import parseaddr
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request, Query, BackgroundTasks, Depends, Form
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from aidwatch.auth import (
    check_credentials,
    is_admin,
    login_redirect,
    require_admin,
    safe_next,
    session_secret,
)
from aidwatch.security import (
    SECURITY_HEADERS,
    LoginThrottle,
    allowed_origin_hosts,
    check_production_settings,
    client_address,
    cookie_https_only,
    is_same_origin,
    login_required_for_all,
    safe_markdown,
)
from aidwatch.config import (
    load_config,
    save_config,
    AppConfig,
    ScheduleConfig,
    WeightsConfig,
    SourcesConfig,
    RSSSource,
    SearchQuerySource,
    ProspectsConfig,
    NewsletterConfig,
    parse_targets,
    format_targets,
    parse_offers,
    format_offers,
    parse_countries,
)
from aidwatch.db import (
    init_db,
    get_items,
    get_latest_item_date,
    get_item_by_id,
    set_item_review,
    set_item_tags,
    get_review_counts,
    REVIEW_STATUSES,
    bulk_review_pending,
    get_approved_items,
    create_newsletter,
    get_newsletters,
    get_newsletter,
    update_newsletter,
    set_newsletter_status,
    delete_newsletter,
    record_newsletter_send,
    get_newsletter_sends,
    get_digest,
    get_all_digests,
    get_ingestion_runs,
    mark_interrupted_runs,
    get_prospects,
    get_signals,
    get_proposals,
    get_proposal,
    set_proposal_status,
    delete_company,
)
from aidwatch.digest import refresh_digest
from aidwatch.newsletter import (
    MailError, issue_items, mail_configured, parse_recipients, render_markdown, send_issue, snapshot_item,
)
from aidwatch.prospects import heat_score, country_name, COUNTRIES
from aidwatch.scheduler import (
    init_scheduler,
    run_ingestion_job,
    get_scheduler_status,
    get_current_run,
    get_next_run_time,
    reschedule_job,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("aidwatch.main")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: init db & scheduler
    check_production_settings()
    init_db()
    # Runs still marked RUNNING belong to a previous process that stopped mid-run
    interrupted = mark_interrupted_runs()
    if interrupted:
        logger.warning(f"Marked {interrupted} unfinished ingestion run(s) as INTERRUPTED.")
    try:
        init_scheduler()
    except Exception as e:
        logger.warning(f"Could not start background scheduler: {e}")
    yield
    # Shutdown

# The interactive API docs are not needed and would list every route to visitors
app = FastAPI(title="AI & Data Watch", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

OPEN_PATHS = ("/login", "/logout", "/healthz", "/static/")
_allowed_hosts = allowed_origin_hosts()
login_throttle = LoginThrottle()


@app.middleware("http")
async def guard_requests(request: Request, call_next):
    """Refuse cross-site form posts, optionally require a login for every page, add security headers."""
    path = request.url.path
    if request.method not in ("GET", "HEAD", "OPTIONS") and not is_same_origin(request.headers, _allowed_hosts):
        logger.warning(f"Refused cross-site {request.method} {path}")
        return PlainTextResponse("Cross-site request refused.", status_code=403)
    if login_required_for_all() and not is_admin(request) and not path.startswith(OPEN_PATHS):
        if request.headers.get("hx-request"):
            return PlainTextResponse("Login required.", status_code=401, headers={"HX-Redirect": "/login"})
        return login_redirect(request)
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


# Added after guard_requests so the session is loaded before the guard reads it
app.add_middleware(
    SessionMiddleware,
    secret_key=session_secret(),
    same_site="lax",
    https_only=cookie_https_only(),
    max_age=12 * 3600,
)


@app.get("/healthz")
async def healthz():
    """For load balancers and container health checks: the app is up and the database answers."""
    try:
        get_review_counts()
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return JSONResponse({"status": "error"}, status_code=503)
    return {"status": "ok"}


app.mount("/static", StaticFiles(directory="static"), name="static")

# Template setup
templates = Jinja2Templates(directory="templates")

# Helper filter to parse json in templates
def parse_json(value: str):
    try:
        return json.loads(value)
    except Exception:
        return {}

templates.env.filters["parse_json"] = parse_json
# Every template can check `is_admin(request)` to show or hide admin controls
templates.env.globals["is_admin"] = is_admin
# Pending count for the Review badge in the header (admins only)
templates.env.globals["pending_review_count"] = lambda: get_review_counts()["pending"]


def _to_datetime(value) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def format_datetime(value) -> str:
    dt = _to_datetime(value)
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "—"


def format_duration(seconds) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def run_duration(run: dict) -> str:
    start, end = _to_datetime(run.get("started_at")), _to_datetime(run.get("finished_at"))
    if not start or not end:
        return "—"
    return format_duration((end - start).total_seconds())


def time_until(value) -> str:
    dt = _to_datetime(value)
    if not dt:
        return ""
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    seconds = (dt - now).total_seconds()
    return "now" if seconds <= 0 else "in " + format_duration(seconds)


def time_since(value) -> str:
    dt = _to_datetime(value)
    if not dt:
        return ""
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    return format_duration(max((now - dt).total_seconds(), 0))


templates.env.filters["datetime"] = format_datetime
templates.env.filters["duration"] = format_duration
templates.env.filters["run_duration"] = run_duration
templates.env.filters["time_until"] = time_until
templates.env.filters["time_since"] = time_since
templates.env.filters["format_targets"] = format_targets
templates.env.filters["format_offers"] = format_offers
templates.env.filters["country_name"] = country_name

PERIODS = {"latest": "Latest day", "7d": "Last 7 days", "all": "All time"}


def resolve_period(period: Optional[str]) -> dict:
    """Map a feed period to get_items date filters. Unknown values fall back to the latest day."""
    from datetime import datetime, timedelta
    if period == "all":
        return {}
    if period == "7d":
        return {"date_from": (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")}
    latest = get_latest_item_date()
    return {"date": latest} if latest else {}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    config = load_config()
    items = get_items(limit=50, hide_rejected=True, **resolve_period("latest"))
    digests = get_all_digests(limit=10)
    
    # Load today's digest if available
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    latest_digest = get_digest(today)
    if not latest_digest and digests:
        latest_digest = get_digest(digests[0]["date"])

    digest_html = ""
    if latest_digest:
        digest_html = safe_markdown(latest_digest["markdown_content"], ["tables", "fenced_code"])

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "items": items,
            "themes": config.themes,
            "industries": config.industries,
            "periods": PERIODS,
            "digests": digests,
            "current_digest": latest_digest,
            "current_digest_html": digest_html,
            "status": get_scheduler_status(),
            "active_page": "feed"
        }
    )

@app.get("/items", response_class=HTMLResponse)
async def list_items(
    request: Request,
    query: Optional[str] = Query(None),
    theme: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    min_score: Optional[float] = Query(None),
    period: Optional[str] = Query(None),
):
    # An explicit date wins; otherwise the period decides the window
    window = {"date": date} if date else resolve_period(period)
    items = get_items(
        query=query,
        theme=theme,
        industry=industry,
        min_score=min_score,
        limit=50,
        hide_rejected=True,
        **window,
    )
    return templates.TemplateResponse(
        request=request,
        name="partials/item_list.html",
        context={"items": items}
    )

@app.get("/items/{item_id}", response_class=HTMLResponse)
async def item_detail(request: Request, item_id: int):
    item = get_item_by_id(item_id)
    # Rejected signals stay visible to admins only
    if not item or (item["review_status"] == "rejected" and not is_admin(request)):
        return HTMLResponse("<div class='p-4 text-red-500'>Item not found.</div>", status_code=404)

    breakdown = parse_json(item["score_breakdown_json"])
    return templates.TemplateResponse(
        request=request,
        name="partials/item_modal.html",
        context={"item": item, "breakdown": breakdown, **_tag_options()}
    )


# ─────────────────────────────────────────────────────────────────────────────
# Review workflow (admin only): approve / reject signals and correct their tags
# ─────────────────────────────────────────────────────────────────────────────

def _tag_options() -> dict:
    config = load_config()
    return {"themes": config.themes, "industries": config.industries}


@app.get("/review", response_class=HTMLResponse)
async def review_page(request: Request, status: str = Query("pending")):
    if not is_admin(request):
        return login_redirect(request)
    if status not in REVIEW_STATUSES:
        status = "pending"
    return templates.TemplateResponse(
        request=request,
        name="review.html",
        context={
            "items": get_items(review_status=status, limit=100),
            "counts": get_review_counts(),
            "current_status": status,
            "active_page": "review",
            **_tag_options(),
        },
    )


@app.post("/items/{item_id}/review", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def item_review(request: Request, item_id: int, status: str = Form(...)):
    item = get_item_by_id(item_id)
    if status not in REVIEW_STATUSES or not item:
        return HTMLResponse("Invalid item or status.", status_code=400)
    set_item_review(item_id, status)
    # A rejection (or its undo) changes which signals belong in that day's digest
    if "rejected" in (status, item["review_status"]):
        refresh_digest(item["ingested_date"])
    response = templates.TemplateResponse(
        request=request,
        name="partials/review_actions.html",
        context={"item": get_item_by_id(item_id), "oob_counts": get_review_counts()},
    )
    # Lets the feed reload its list behind an open detail view
    response.headers["HX-Trigger"] = "review-changed"
    return response


@app.post("/review/bulk", dependencies=[Depends(require_admin)])
async def review_bulk(action: str = Form(...), threshold: float = Form(...)):
    """Reject pending signals below a score, or approve those at or above it."""
    if action == "reject_below":
        dates = bulk_review_pending("rejected", below=threshold)
    elif action == "approve_from":
        dates = bulk_review_pending("approved", at_least=threshold)
    else:
        return HTMLResponse("Unknown bulk action.", status_code=400)
    if action == "reject_below":
        for date in dates:
            refresh_digest(date)
    return RedirectResponse("/review", status_code=303)


@app.post("/items/{item_id}/tags", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def item_tags(request: Request, item_id: int, theme: str = Form(...), industry: str = Form(...)):
    item = get_item_by_id(item_id)
    options = _tag_options()
    # Only the configured taxonomy is allowed, plus whatever the item already carries
    if (
        not item
        or theme not in options["themes"] + [item["theme"]]
        or industry not in options["industries"] + [item["industry"]]
    ):
        return HTMLResponse("Invalid item or tag.", status_code=400)
    set_item_tags(item_id, theme, industry)
    refresh_digest(item["ingested_date"])  # the digest groups signals by theme
    response = templates.TemplateResponse(
        request=request,
        name="partials/review_tags.html",
        context={"item": get_item_by_id(item_id), "saved": True, **options},
    )
    response.headers["HX-Trigger"] = "review-changed"
    return response


# ─────────────────────────────────────────────────────────────────────────────
# Newsletter (admin only): compose an issue from approved signals, export it
# ─────────────────────────────────────────────────────────────────────────────

def _valid_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except (TypeError, ValueError):
        return False


@app.get("/newsletters", response_class=HTMLResponse)
async def newsletters_page(request: Request):
    if not is_admin(request):
        return login_redirect(request)
    from datetime import timedelta
    today = datetime.now()
    issues = get_newsletters()
    for issue in issues:
        issue["item_count"] = len(issue_items(issue))
    return templates.TemplateResponse(
        request=request,
        name="newsletters.html",
        context={
            "issues": issues,
            "default_from": (today - timedelta(days=6)).strftime("%Y-%m-%d"),
            "default_to": today.strftime("%Y-%m-%d"),
            "approved_count": get_review_counts()["approved"],
            "active_page": "newsletters",
        },
    )


@app.post("/newsletters", dependencies=[Depends(require_admin)])
async def newsletter_create(title: str = Form(""), date_from: str = Form(...), date_to: str = Form(...)):
    if not (_valid_date(date_from) and _valid_date(date_to)) or date_from > date_to:
        return HTMLResponse("Invalid date range.", status_code=400)
    title = title.strip() or f"AI & Data Watch · {date_from} to {date_to}"
    # A new issue starts with every approved signal of the period, best score first
    items = [snapshot_item(i) for i in get_approved_items(date_from, date_to)]
    issue_id = create_newsletter(title, date_from, date_to, json.dumps(items))
    return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)


@app.get("/newsletters/{issue_id}", response_class=HTMLResponse)
async def newsletter_edit(request: Request, issue_id: int, saved: int = Query(0)):
    if not is_admin(request):
        return login_redirect(request)
    issue = get_newsletter(issue_id)
    if not issue:
        return RedirectResponse("/newsletters", status_code=303)
    items = issue_items(issue)
    included = {i["item_id"] for i in items}
    available = [
        snapshot_item(i) for i in get_approved_items(issue["date_from"], issue["date_to"])
        if i["id"] not in included
    ]
    return templates.TemplateResponse(
        request=request,
        name="newsletter_edit.html",
        context={
            "issue": issue, "items": items, "available": available, "saved": bool(saved),
            "active_page": "newsletters",
            "flash": request.session.pop("flash", None),
            "mail_ready": mail_configured(),
            "recipients": load_config().newsletter.recipients,
            "default_test_to": parseaddr(os.getenv("MAIL_FROM", ""))[1],
            "sends": get_newsletter_sends(issue_id),
        },
    )


@app.post("/newsletters/{issue_id}", dependencies=[Depends(require_admin)])
async def newsletter_save(request: Request, issue_id: int):
    issue = get_newsletter(issue_id)
    if not issue or issue["status"] != "draft":
        return HTMLResponse("Only a draft issue can be edited.", status_code=400)
    form = await request.form()
    kept = {i["item_id"]: i for i in issue_items(issue)}
    items = []
    # The order of the posted blocks is the order of the issue
    for raw_id, title, summary in zip(form.getlist("item_id"), form.getlist("item_title"), form.getlist("item_summary")):
        try:
            item_id = int(raw_id)
        except ValueError:
            continue
        entry = kept.get(item_id)
        if entry is None:
            # Newly added: only approved signals can go into an issue
            source = get_item_by_id(item_id)
            if not source or source["review_status"] != "approved":
                continue
            entry = snapshot_item(source)
        if item_id in {i["item_id"] for i in items}:
            continue
        items.append({
            **entry,
            "title": title.strip() or entry["title"],
            "summary": summary.replace("\r\n", "\n").strip() or entry["summary"],
        })
    update_newsletter(
        issue_id,
        (form.get("title") or "").strip() or issue["title"],
        (form.get("intro") or "").replace("\r\n", "\n").strip(),
        json.dumps(items),
    )
    return RedirectResponse(f"/newsletters/{issue_id}?saved=1", status_code=303)


@app.post("/newsletters/{issue_id}/status", dependencies=[Depends(require_admin)])
async def newsletter_status(issue_id: int, status: str = Form(...)):
    issue = get_newsletter(issue_id)
    if status not in ("draft", "final") or not issue:
        return HTMLResponse("Invalid issue or status.", status_code=400)
    if issue["status"] == "sent":
        return HTMLResponse("A sent issue is a record and cannot be reopened.", status_code=400)
    set_newsletter_status(issue_id, status)
    return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)


def _email_html(issue: dict) -> str:
    return templates.get_template("newsletter_email.html").render(
        issue=issue,
        items=issue_items(issue),
        intro_html=safe_markdown(issue["intro"]) if issue["intro"].strip() else "",
    )


# Plain `def`: SMTP is blocking, so FastAPI runs these in a worker thread
@app.post("/newsletters/{issue_id}/send-test", dependencies=[Depends(require_admin)])
def newsletter_send_test(request: Request, issue_id: int, to: str = Form(...)):
    """Send the saved version to one address. Nothing is recorded and the status does not change."""
    issue = get_newsletter(issue_id)
    if not issue:
        return RedirectResponse("/newsletters", status_code=303)
    try:
        recipients = parse_recipients(to)[:1]
        _, failed = send_issue(issue, _email_html(issue), recipients, subject_prefix="[Test] ")
        if failed:
            raise MailError(f"{recipients[0]} was refused: {failed[recipients[0]]}")
        request.session["flash"] = {"ok": True, "text": f"Test sent to {recipients[0]}."}
    except (MailError, ValueError) as e:
        request.session["flash"] = {"ok": False, "text": str(e)}
    return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)


@app.post("/newsletters/{issue_id}/send", dependencies=[Depends(require_admin)])
def newsletter_send(request: Request, issue_id: int):
    """Send a final issue to the recipients set in Settings, once."""
    issue = get_newsletter(issue_id)
    if not issue:
        return RedirectResponse("/newsletters", status_code=303)
    if issue["status"] != "final":
        return HTMLResponse("Only a final issue that has not been sent can be sent.", status_code=400)
    try:
        delivered, failed = send_issue(issue, _email_html(issue), load_config().newsletter.recipients)
    except MailError as e:
        request.session["flash"] = {"ok": False, "text": str(e)}
        return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)
    if not delivered:
        # Nothing went out, so the issue stays final and can be sent again
        reason = next(iter(failed.values()), "")
        request.session["flash"] = {"ok": False, "text": f"No recipient accepted the message. {reason}".strip()}
        return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)
    record_newsletter_send(issue_id, os.getenv("ADMIN_USERNAME", "admin"), delivered, list(failed))
    logger.info(f"Newsletter {issue_id} sent to {len(delivered)} recipient(s), {len(failed)} failed.")
    text = f"Sent to {len(delivered)} recipient{'' if len(delivered) == 1 else 's'}."
    if failed:
        text += " Not delivered to: " + ", ".join(failed) + "."
    request.session["flash"] = {"ok": not failed, "text": text}
    return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)


@app.post("/newsletters/{issue_id}/delete", dependencies=[Depends(require_admin)])
async def newsletter_delete(issue_id: int):
    issue = get_newsletter(issue_id)
    if issue and issue["status"] == "sent":
        return HTMLResponse("A sent issue is a record and cannot be deleted.", status_code=400)
    delete_newsletter(issue_id)
    return RedirectResponse("/newsletters", status_code=303)


@app.get("/newsletters/{issue_id}/export.{fmt}", dependencies=[Depends(require_admin)])
async def newsletter_export(request: Request, issue_id: int, fmt: str, download: int = Query(0)):
    from fastapi.responses import PlainTextResponse
    issue = get_newsletter(issue_id)
    if not issue or fmt not in ("md", "html"):
        return PlainTextResponse("Not found", status_code=404)
    headers = {"Content-Disposition": f'attachment; filename="newsletter-{issue_id}.{fmt}"'} if download else {}
    if fmt == "md":
        return PlainTextResponse(render_markdown(issue), media_type="text/markdown" if download else "text/plain", headers=headers)
    return templates.TemplateResponse(
        request=request,
        name="newsletter_email.html",
        context={
            "issue": issue,
            "items": issue_items(issue),
            "intro_html": safe_markdown(issue["intro"]) if issue["intro"].strip() else "",
        },
        headers=headers,
    )

@app.get("/digest/{target_date}", response_class=HTMLResponse)
async def view_digest(request: Request, target_date: str):
    digest = get_digest(target_date)
    if not digest:
        # The date comes from the address bar: escape it before putting it in the page
        return HTMLResponse(
            f"<div class='text-gray-400 p-8 text-center italic'>No digest generated for {html.escape(target_date)}.</div>"
        )
    html_content = safe_markdown(digest["markdown_content"], ["tables", "fenced_code"])
    return templates.TemplateResponse(
        request=request,
        name="partials/digest_content.html",
        context={"digest": digest, "html_content": html_content}
    )

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = Query("/")):
    if is_admin(request):
        return RedirectResponse(safe_next(next), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"next": safe_next(next), "active_page": "login"}
    )

@app.post("/login", response_class=HTMLResponse)
async def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
):
    client = client_address(request.headers, request.client.host if request.client else "")
    wait = login_throttle.retry_after(client)
    if wait:
        error, status = f"Too many failed attempts. Try again in {max(1, round(wait / 60))} minute(s).", 429
    elif check_credentials(username, password):
        login_throttle.reset(client)
        request.session.clear()
        request.session["is_admin"] = True
        return RedirectResponse(safe_next(next), status_code=303)
    else:
        login_throttle.record_failure(client)
        logger.warning(f"Failed admin login from {client}")
        error, status = "Wrong username or password.", 401
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"next": safe_next(next), "username": username, "error": error, "active_page": "login"},
        status_code=status,
    )

@app.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)

@app.post("/run", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def trigger_run(request: Request, background_tasks: BackgroundTasks):
    status = get_scheduler_status()
    if not status.get("is_running"):
        background_tasks.add_task(run_ingestion_job, triggered_by="manual")
    return templates.TemplateResponse(
        request=request,
        name="partials/run_button.html",
        context={"status": {"is_running": True}}
    )

@app.get("/run/status", response_class=HTMLResponse)
async def check_run_status(request: Request):
    status = get_scheduler_status()
    return templates.TemplateResponse(
        request=request,
        name="partials/run_button.html",
        context={"status": status}
    )

def _live_run_context() -> dict:
    return {"current_run": get_current_run(), "next_run_time": get_next_run_time()}


@app.get("/runs", response_class=HTMLResponse)
async def runs_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="runs.html",
        context={**_live_run_context(), "runs": get_ingestion_runs(limit=50), "active_page": "runs"}
    )

@app.get("/runs/live", response_class=HTMLResponse)
async def runs_live(request: Request, was_running: int = Query(0)):
    context = _live_run_context()
    response = templates.TemplateResponse(request=request, name="partials/run_live.html", context=context)
    # A run started or finished since the last poll: tell the history table to reload
    if bool(was_running) != (context["current_run"] is not None):
        response.headers["HX-Trigger"] = "runs-changed"
    return response

@app.get("/runs/history", response_class=HTMLResponse)
async def runs_history(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="partials/run_history.html",
        context={"runs": get_ingestion_runs(limit=50)}
    )

@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    if not is_admin(request):
        return login_redirect(request)
    config = load_config()
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "config": config,
            "active_page": "settings"
        }
    )

@app.post("/settings", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def save_settings(request: Request):
    form = await request.form()
    success_message = None
    error_message = None

    try:
        # Parse schedule
        schedule_time = form.get("schedule_time", "07:00")
        hour, minute = (int(x) for x in schedule_time.split(":"))

        # Parse weights
        weight_relevance = float(form.get("weight_relevance", 0.50))
        weight_tier = float(form.get("weight_tier", 0.30))
        weight_recency = float(form.get("weight_recency", 0.20))

        # Parse tiers
        tier_1 = int(form.get("tier_1", 100))
        tier_2 = int(form.get("tier_2", 70))
        tier_3 = int(form.get("tier_3", 40))

        # Parse interest profile
        interest_profile = form.get("interest_profile", "").strip()

        # Parse themes and industries (one per line)
        themes = [t.strip() for t in form.get("themes", "").splitlines() if t.strip()]
        industries = [i.strip() for i in form.get("industries", "").splitlines() if i.strip()]

        # Parse RSS feeds (multi-value fields from array inputs)
        rss_names = form.getlist("rss_name[]")
        rss_urls = form.getlist("rss_url[]")
        rss_tiers = form.getlist("rss_tier[]")
        rss_sources = [
            RSSSource(name=n, url=u, tier=t)
            for n, u, t in zip(rss_names, rss_urls, rss_tiers)
            if n.strip() and u.strip()
        ]

        # Parse search queries
        query_names = form.getlist("query_name[]")
        query_strings = form.getlist("query_string[]")
        query_tiers = form.getlist("query_tier[]")
        query_maxes = form.getlist("query_max[]")
        search_sources = [
            SearchQuerySource(name=n, query=q, tier=t, max_results=int(m))
            for n, q, t, m in zip(query_names, query_strings, query_tiers, query_maxes)
            if n.strip() and q.strip()
        ]

        # Build and validate config
        new_config = AppConfig(
            schedule=ScheduleConfig(hour=hour, minute=minute),
            weights=WeightsConfig(tier=weight_tier, relevance=weight_relevance, recency=weight_recency),
            tiers={"tier_1": tier_1, "tier_2": tier_2, "tier_3": tier_3},
            interest_profile=interest_profile,
            themes=themes,
            industries=industries,
            sources=SourcesConfig(rss=rss_sources, search_queries=search_sources),
            prospects=ProspectsConfig(
                enabled=form.get("prospects_enabled") == "1",
                countries=parse_countries(form.get("prospects_countries", "")),
                industries=[i.strip() for i in form.get("prospects_industries", "").splitlines() if i.strip()],
                targets=parse_targets(form.get("prospects_targets", "")),
                offers=parse_offers(form.get("prospects_offers", "")),
                signal_keywords=form.get("prospects_keywords", "").strip(),
                max_results_per_query=int(form.get("prospects_max_results", 5)),
                lookback_days=int(form.get("prospects_lookback", 14)),
                min_confidence=int(form.get("prospects_min_confidence", 50)),
                retention_days=int(form.get("prospects_retention", 365)),
            ),
            newsletter=NewsletterConfig(recipients=parse_recipients(form.get("newsletter_recipients", ""))),
        )

        save_config(new_config)
        reschedule_job(new_config)

        success_message = (
            f"Configuration saved. Daily ingestion rescheduled to "
            f"{hour:02d}:{minute:02d}. Backup written to config.yaml.bak."
        )

    except Exception as e:
        logger.error(f"Failed to save settings: {e}")
        error_message = str(e)

    config = load_config()
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "config": config,
            "active_page": "settings",
            "success_message": success_message,
            "error_message": error_message
        }
    )



# ─────────────────────────────────────────────────────────────────────────────
# Prospect Watch (admin only: proposals are internal commercial material)
# ─────────────────────────────────────────────────────────────────────────────

PROPOSAL_STATUSES = ("draft", "approved", "discarded")


@app.get("/prospects", response_class=HTMLResponse)
async def prospects_page(
    request: Request,
    country: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    status: str = Query("draft"),
):
    if not is_admin(request):
        return login_redirect(request)
    config = load_config()
    prospects = get_prospects(country=country or None, industry=industry or None)
    for p in prospects:
        p["heat"] = heat_score(p)
    prospects.sort(key=lambda p: p["heat"], reverse=True)
    proposals = get_proposals(status=status if status in PROPOSAL_STATUSES else None, limit=100)
    if country:
        proposals = [p for p in proposals if p["country"] == country]
    if industry:
        proposals = [p for p in proposals if p["industry"] == industry]
    countries = sorted(set(config.prospects.countries) | {t.country for t in config.prospects.targets if t.country})
    industries = sorted(set(config.prospects.industries) | {t.industry for t in config.prospects.targets if t.industry})
    return templates.TemplateResponse(
        request=request,
        name="prospects.html",
        context={
            "config": config.prospects,
            "prospects": prospects,
            "proposals": proposals,
            "countries": countries,
            "industries": industries,
            "filters": {"country": country or "", "industry": industry or "", "status": status},
            "statuses": PROPOSAL_STATUSES + ("all",),
            "status": get_scheduler_status(),
            "active_page": "prospects",
        },
    )


@app.get("/prospects/company/{key}", response_class=HTMLResponse)
async def prospect_detail(request: Request, key: str):
    if not is_admin(request):
        return login_redirect(request)
    signals = get_signals(company_key=key, limit=200)
    if not signals:
        return RedirectResponse("/prospects", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="prospect_detail.html",
        context={
            "company": signals[0],
            "signals": signals,
            "proposals": get_proposals(company_key=key, limit=50),
            "active_page": "prospects",
        },
    )


@app.post("/prospects/company/{key}/delete", dependencies=[Depends(require_admin)])
async def prospect_delete(key: str):
    delete_company(key)
    return RedirectResponse("/prospects", status_code=303)


@app.post("/prospects/run", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def prospects_run(request: Request, background_tasks: BackgroundTasks):
    if not get_scheduler_status().get("is_running"):
        background_tasks.add_task(run_ingestion_job, triggered_by="manual", jobs=("prospects",))
    return HTMLResponse(
        '<span class="chip chip-brand">Prospect Watch started · follow it on <a class="underline" href="/runs">Runs</a></span>'
    )


@app.post("/proposals/{proposal_id}/status", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def proposal_status(request: Request, proposal_id: int, status: str = Form(...)):
    if status not in PROPOSAL_STATUSES or not get_proposal(proposal_id):
        return HTMLResponse("Invalid proposal or status.", status_code=400)
    set_proposal_status(proposal_id, status)
    return templates.TemplateResponse(
        request=request,
        name="partials/proposal_card.html",
        context={"p": get_proposal(proposal_id)},
    )


@app.get("/proposals/{proposal_id}.md", dependencies=[Depends(require_admin)])
async def proposal_markdown(proposal_id: int):
    from fastapi.responses import PlainTextResponse
    p = get_proposal(proposal_id)
    if not p:
        return PlainTextResponse("Not found", status_code=404)
    # Keep the order the signals were cited in ([1], [2], ...)
    by_id = {s["id"]: s for s in get_signals(company_key=p["company_key"], limit=500)}
    sources = [by_id[i] for i in parse_json(p["signal_ids"] or "[]") if i in by_id]
    lines = [
        f"# {p['title']}",
        f"**{p['company']}** · {p['industry'] or ''} · {country_name(p['country']) if p['country'] else ''}",
        "",
        "## Need", p["need"], "",
        "## Proposed project", p["project"], "",
        "## Why now", p["why_now"], "",
        "## Indicative scope", p["scope"] or "", "",
        "## First-contact angle", p["contact_angle"] or "", "",
        f"_Matched service line: {p['matched_offer'] or 'None'} · confidence {p['confidence']}/100 · "
        f"AI-drafted ({p['llm_model']}), to be reviewed before use._",
        "",
        "## Sources",
    ]
    lines += [f"{i}. [{s['title']}]({s['source_url']})" for i, s in enumerate(sources, start=1)]
    filename = f"proposal-{p['company_key']}-{p['id']}.md"
    return PlainTextResponse("\n".join(lines), media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})
