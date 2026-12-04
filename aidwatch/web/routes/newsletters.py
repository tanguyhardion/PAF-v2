"""Newsletter (admin only): an issue starts with the period's top picks (newsletter.py), an admin adds a few
signals by hand, edits it, exports it and emails it."""

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Optional
from email.utils import parseaddr

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.config import load_config
from aidwatch.db import (
    claim_newsletter_send,
    create_newsletter,
    get_briefing,
    get_briefings,
    delete_newsletter,
    get_feed_items,
    get_feedback_counts,
    get_item_by_id,
    get_newsletter,
    get_newsletter_sends,
    get_newsletters,
    record_newsletter_send,
    release_newsletter_send,
    set_newsletter_status,
    update_newsletter,
)
from aidwatch.feedback import attach_feedback, summarise
from aidwatch.newsletter import (
    DEFAULT_TOP,
    MAX_ADDED,
    TOP_CHOICES,
    MailError,
    added_count,
    interest_score,
    rank_by_interest,
    top_picks,
    group_by_theme,
    issue_items,
    overview_intro,
    mail_configured,
    parse_recipients,
    render_markdown,
    send_issue,
    snapshot_item,
)
from aidwatch.security import safe_markdown
from aidwatch.stories import one_per_story
from aidwatch.web.templating import templates

logger = logging.getLogger("aidwatch.web")
router = APIRouter()


def _valid_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except (TypeError, ValueError):
        return False


def app_url(request: Request) -> str:
    """The app's public address, for the links in an email: APP_URL when set, else the address this admin uses."""
    return (os.getenv("APP_URL", "").strip() or str(request.base_url)).rstrip("/")


def _email_context(issue: dict, base_url: str = "") -> dict:
    return {
        "issue": issue,
        "items": issue_items(issue),
        "groups": group_by_theme(issue_items(issue)),
        "intro_html": safe_markdown(issue["intro"]) if issue["intro"].strip() else "",
        "app_url": base_url,
    }


def _period_signals(date_from: str, date_to: str) -> list:
    """The period's signals in the feed, one per story, with their feedback."""
    return attach_feedback(one_per_story(get_feed_items(date_from, date_to)))


def _with_interest(entries: list) -> list:
    """Issue entries with the live feedback of their signal (`fb`) and its interest score, for the editor."""
    counts = get_feedback_counts([int(e["item_id"]) for e in entries])
    for entry in entries:
        entry["fb"] = summarise(counts.get(int(entry["item_id"]), {}))
        entry["interest"] = interest_score(entry["fb"])
    return entries


def _period_overview(date_from: str, date_to: str) -> Optional[dict]:
    """The latest published overview whose period overlaps the issue's, or None."""
    for summary in get_briefings(limit=50):
        if summary["date_from"] <= date_to and summary["date_to"] >= date_from:
            return get_briefing(summary["id"])
    return None


def _email_html(issue: dict, base_url: str = "") -> str:
    return templates.get_template("newsletter_email.html").render(**_email_context(issue, base_url))


def _flash(request: Request, ok: bool, text: str) -> None:
    """A one-time message shown on the next page load of the issue."""
    request.session["flash"] = {"ok": ok, "text": text}


def _back_to(issue_id: int) -> RedirectResponse:
    return RedirectResponse(f"/newsletters/{issue_id}", status_code=303)


@router.get("/newsletters", response_class=HTMLResponse)
async def newsletters_page(request: Request):
    if not is_admin(request):
        return login_redirect(request)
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
            "top_choices": {str(n): f"Top {n}" for n in TOP_CHOICES},
            "default_top": str(DEFAULT_TOP),
            "max_added": MAX_ADDED,
            "active_page": "newsletters",
            "flash": request.session.pop("flash", None),
        },
    )


@router.post("/newsletters", dependencies=[Depends(require_admin)])
async def newsletter_create(request: Request, title: str = Form(""), date_from: str = Form(...),
                            date_to: str = Form(...), top: int = Form(DEFAULT_TOP)):
    if not (_valid_date(date_from) and _valid_date(date_to)) or date_from > date_to:
        return HTMLResponse("Invalid date range.", status_code=400)
    signals = _period_signals(date_from, date_to)
    if not signals:
        # The editor only offers the period's signals: an empty issue could only be deleted
        _flash(request, False, f"No signal in the feed from {date_from} to {date_to}. Pick a wider period.")
        return RedirectResponse("/newsletters", status_code=303)
    title = title.strip() or f"AI & Data Watch · {date_from} to {date_to}"
    # A new issue starts with the period's top picks: what the team read and found most useful
    count = top if top in TOP_CHOICES else DEFAULT_TOP
    items = [snapshot_item(i, "auto") for i in top_picks(signals, count)]
    issue_id = create_newsletter(title, date_from, date_to, json.dumps(items))
    # The introduction starts from the Overview of the period, when one is published
    intro = overview_intro(_period_overview(date_from, date_to))
    if intro:
        update_newsletter(issue_id, title, intro, json.dumps(items))
    return _back_to(issue_id)


@router.get("/newsletters/{issue_id}", response_class=HTMLResponse)
async def newsletter_edit(request: Request, issue_id: int, saved: int = Query(0)):
    if not is_admin(request):
        return login_redirect(request)
    issue = get_newsletter(issue_id)
    if not issue:
        return RedirectResponse("/newsletters", status_code=303)
    items = _with_interest(issue_items(issue))
    included = {i["item_id"] for i in items}
    # The period's other signals, most interesting first, to add by hand
    available = _with_interest([
        snapshot_item(i, "manual") for i in rank_by_interest(_period_signals(issue["date_from"], issue["date_to"]))
        if i["id"] not in included
    ])
    return templates.TemplateResponse(
        request=request,
        name="newsletter_edit.html",
        context={
            "issue": issue,
            "items": items,
            "available": available,
            "added": added_count(items),
            "max_added": MAX_ADDED,
            "saved": bool(saved),
            "active_page": "newsletters",
            "flash": request.session.pop("flash", None),
            "mail_ready": mail_configured(),
            "recipients": load_config().newsletter.recipients,
            "default_test_to": parseaddr(os.getenv("MAIL_FROM", ""))[1],
            "sends": get_newsletter_sends(issue_id),
        },
    )


@router.post("/newsletters/{issue_id}", dependencies=[Depends(require_admin)])
async def newsletter_save(request: Request, issue_id: int):
    issue = get_newsletter(issue_id)
    if not issue or issue["status"] != "draft":
        return HTMLResponse("Only a draft issue can be edited.", status_code=400)
    form = await request.form()
    kept = {i["item_id"]: i for i in issue_items(issue)}
    items, seen, added, refused = [], set(), 0, 0
    # The order of the posted blocks is the order of the issue
    for raw_id, title, summary in zip(form.getlist("item_id"), form.getlist("item_title"), form.getlist("item_summary")):
        try:
            item_id = int(raw_id)
        except ValueError:
            continue
        if item_id in seen:
            continue
        entry = kept.get(item_id)
        if entry is None:
            # Newly added by hand: a signal still in the feed
            source = get_item_by_id(item_id)
            if not source or source["review_status"] == "rejected":
                continue
            entry = snapshot_item(source, "manual")
        if entry.get("pick") == "manual":
            # At most MAX_ADDED signals added by hand; the picks are not limited
            if added >= MAX_ADDED:
                refused += 1
                continue
            added += 1
        seen.add(item_id)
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
    if refused:
        _flash(request, False, f"At most {MAX_ADDED} signals can be added by hand; "
                               f"{refused} more {'was' if refused == 1 else 'were'} left out.")
    return RedirectResponse(f"/newsletters/{issue_id}?saved=1", status_code=303)


@router.post("/newsletters/{issue_id}/intro", dependencies=[Depends(require_admin)])
async def newsletter_intro(request: Request, issue_id: int):
    """Replace a draft's introduction with one drafted from the published Overview of its period."""
    issue = get_newsletter(issue_id)
    if not issue or issue["status"] != "draft":
        return HTMLResponse("Only a draft issue can be edited.", status_code=400)
    intro = overview_intro(_period_overview(issue["date_from"], issue["date_to"]))
    if not intro:
        _flash(request, False, "No published Overview covers this period. Publish one on the Overview page first.")
        return _back_to(issue_id)
    update_newsletter(issue_id, issue["title"], intro, issue["items_json"])
    _flash(request, True, "Introduction drafted from the Overview. Edit it as needed.")
    return _back_to(issue_id)


@router.post("/newsletters/{issue_id}/status", dependencies=[Depends(require_admin)])
async def newsletter_status(issue_id: int, status: str = Form(...)):
    issue = get_newsletter(issue_id)
    if status not in ("draft", "final") or not issue:
        return HTMLResponse("Invalid issue or status.", status_code=400)
    if issue["status"] == "sent":
        return HTMLResponse("A sent issue is a record and cannot be reopened.", status_code=400)
    set_newsletter_status(issue_id, status)
    return _back_to(issue_id)


# Plain `def`: SMTP is blocking, so FastAPI runs these in a worker thread
@router.post("/newsletters/{issue_id}/send-test", dependencies=[Depends(require_admin)])
def newsletter_send_test(request: Request, issue_id: int, to: str = Form(...)):
    """Send the saved version to one address. Nothing is recorded and the status does not change."""
    issue = get_newsletter(issue_id)
    if not issue:
        return RedirectResponse("/newsletters", status_code=303)
    try:
        recipients = parse_recipients(to)[:1]
        base_url = app_url(request)
        _, failed = send_issue(issue, _email_html(issue, base_url), recipients, subject_prefix="[Test] ",
                               app_url=base_url)
        if failed:
            raise MailError(f"{recipients[0]} was refused: {failed[recipients[0]]}")
        _flash(request, True, f"Test sent to {recipients[0]}.")
    except (MailError, ValueError) as e:
        _flash(request, False, str(e))
    return _back_to(issue_id)


@router.post("/newsletters/{issue_id}/send", dependencies=[Depends(require_admin)])
def newsletter_send(request: Request, issue_id: int):
    """Send a final issue to the recipients set in Settings, once. The issue is claimed first (final -> sending), so
    a second post while it is being sent (a retry, another tab, another admin) sends nothing."""
    if not claim_newsletter_send(issue_id):
        issue = get_newsletter(issue_id)
        if not issue:
            return RedirectResponse("/newsletters", status_code=303)
        if issue["status"] in ("sending", "sent"):
            _flash(request, False, "This issue is already being sent." if issue["status"] == "sending"
                   else "This issue was already sent.")
            return _back_to(issue_id)
        return HTMLResponse("Only a final issue that has not been sent can be sent.", status_code=400)
    issue = get_newsletter(issue_id)
    went_out = False
    try:
        base_url = app_url(request)
        delivered, failed = send_issue(issue, _email_html(issue, base_url), load_config().newsletter.recipients,
                                       app_url=base_url)
        went_out = bool(delivered)
    except MailError as e:
        _flash(request, False, str(e))
        return _back_to(issue_id)
    finally:
        # Nothing went out (or the send failed): final again, so it can be sent once the problem is fixed
        if not went_out:
            release_newsletter_send(issue_id)
    if not delivered:
        # Nothing went out, so the issue stays final and can be sent again
        reason = next(iter(failed.values()), "")
        _flash(request, False, f"No recipient accepted the message. {reason}".strip())
        return _back_to(issue_id)
    record_newsletter_send(issue_id, os.getenv("ADMIN_USERNAME", "admin"), delivered, list(failed))
    logger.info(f"Newsletter {issue_id} sent to {len(delivered)} recipient(s), {len(failed)} failed.")
    text = f"Sent to {len(delivered)} recipient{'' if len(delivered) == 1 else 's'}."
    if failed:
        text += " Not delivered to: " + ", ".join(failed) + "."
    _flash(request, not failed, text)
    return _back_to(issue_id)


@router.post("/newsletters/{issue_id}/delete", dependencies=[Depends(require_admin)])
async def newsletter_delete(issue_id: int):
    issue = get_newsletter(issue_id)
    if issue and issue["status"] == "sent":
        return HTMLResponse("A sent issue is a record and cannot be deleted.", status_code=400)
    delete_newsletter(issue_id)
    return RedirectResponse("/newsletters", status_code=303)


@router.get("/newsletters/{issue_id}/export.{fmt}", dependencies=[Depends(require_admin)])
async def newsletter_export(request: Request, issue_id: int, fmt: str, download: int = Query(0)):
    issue = get_newsletter(issue_id)
    if not issue or fmt not in ("md", "html"):
        return PlainTextResponse("Not found", status_code=404)
    headers = {"Content-Disposition": f'attachment; filename="newsletter-{issue_id}.{fmt}"'} if download else {}
    if fmt == "md":
        media_type = "text/markdown" if download else "text/plain"
        return PlainTextResponse(render_markdown(issue, app_url(request)), media_type=media_type, headers=headers)
    return templates.TemplateResponse(
        request=request, name="newsletter_email.html", context=_email_context(issue, app_url(request)),
        headers=headers,
    )
