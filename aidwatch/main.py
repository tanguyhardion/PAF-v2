import os
import json
import logging
import markdown as md_parser
from datetime import datetime
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request, Query, BackgroundTasks, Depends, Form
from fastapi.responses import HTMLResponse, RedirectResponse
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
from aidwatch.config import (
    load_config,
    save_config,
    AppConfig,
    ScheduleConfig,
    WeightsConfig,
    SourcesConfig,
    RSSSource,
    SearchQuerySource
)
from aidwatch.db import (
    init_db,
    get_items,
    get_latest_item_date,
    get_item_by_id,
    get_digest,
    get_all_digests,
    get_ingestion_runs,
    mark_interrupted_runs,
)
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

app = FastAPI(title="AI & Data Watch", lifespan=lifespan)

app.add_middleware(SessionMiddleware, secret_key=session_secret(), same_site="lax")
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
    items = get_items(limit=50, **resolve_period("latest"))
    digests = get_all_digests(limit=10)
    
    # Load today's digest if available
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    latest_digest = get_digest(today)
    if not latest_digest and digests:
        latest_digest = get_digest(digests[0]["date"])

    digest_html = ""
    if latest_digest:
        digest_html = md_parser.markdown(latest_digest["markdown_content"], extensions=["tables", "fenced_code"])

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
    if not item:
        return HTMLResponse("<div class='p-4 text-red-500'>Item not found.</div>", status_code=404)
    
    breakdown = parse_json(item["score_breakdown_json"])
    return templates.TemplateResponse(
        request=request,
        name="partials/item_modal.html",
        context={"item": item, "breakdown": breakdown}
    )

@app.get("/digest/{target_date}", response_class=HTMLResponse)
async def view_digest(request: Request, target_date: str):
    digest = get_digest(target_date)
    if not digest:
        return HTMLResponse(
            f"<div class='text-gray-400 p-8 text-center italic'>No digest generated for {target_date}.</div>"
        )
    html_content = md_parser.markdown(digest["markdown_content"], extensions=["tables", "fenced_code"])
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
    if check_credentials(username, password):
        request.session["is_admin"] = True
        return RedirectResponse(safe_next(next), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"next": safe_next(next), "username": username, "error": "Wrong username or password.", "active_page": "login"},
        status_code=401,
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
            sources=SourcesConfig(rss=rss_sources, search_queries=search_sources)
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

