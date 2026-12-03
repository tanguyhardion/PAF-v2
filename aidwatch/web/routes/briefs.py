"""Topic briefs: written from the feed's current search or filters (the Brief button), then shown, shared and exported.
Anyone who can read the feed can write one; visitors share an hourly limit (see topic_brief.py)."""

import re
import threading
from typing import Optional

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from aidwatch.auth import is_admin
from aidwatch.db import get_topic_brief, get_topic_briefs
from aidwatch.topic_brief import generate_brief, render_brief
from aidwatch.web.routes.feed import describe_filters, feed_filters, filters_query, item_filters
from aidwatch.web.templating import templates

router = APIRouter()

# One brief at a time: a local model is slow and a second request would only queue behind the first
_writing = threading.Lock()


def _back_to_feed(filters: dict, error: str) -> RedirectResponse:
    qs = filters_query(filters, brief_error=error)
    return RedirectResponse(f"/feed?{qs}", status_code=303)


@router.post("/briefs")
def write_brief(
    request: Request,
    query: Optional[str] = Form(None),
    theme: Optional[str] = Form(None),
    industry: Optional[str] = Form(None),
    period: Optional[str] = Form(None),
    min_score: Optional[str] = Form(None),
    sort: Optional[str] = Form(None),
    date: Optional[str] = Form(None),
    place: Optional[str] = Form(None),
    step: Optional[str] = Form(None),
    rewrite: Optional[str] = Form(None),
):
    # A plain (sync) route: FastAPI runs it in a worker thread, so the slow LLM call does not block other pages
    filters = feed_filters(query, theme, industry, period, min_score, sort, date, place, step)
    admin = is_admin(request)
    if not _writing.acquire(blocking=False):
        return _back_to_feed(filters, "busy")
    try:
        result = generate_brief(
            filters, item_filters(filters), describe_filters(filters),
            created_by="admin" if admin else "visitor", rewrite=bool(rewrite) and admin,
        )
    except Exception:
        result = {"error": "failed"}
    finally:
        _writing.release()
    if "error" in result:
        return _back_to_feed(filters, result["error"])
    return RedirectResponse(f"/briefs/{result['brief']['id']}", status_code=303)


@router.get("/briefs/{brief_id}", response_class=HTMLResponse)
async def brief_page(request: Request, brief_id: int):
    brief = get_topic_brief(brief_id)
    shown = render_brief(brief) if brief else None
    return templates.TemplateResponse(
        request=request,
        name="brief.html",
        context={
            "brief": shown,
            "feed_url": "/feed" + (f"?{qs}" if shown and (qs := filters_query(feed_filters(**shown["filters"]))) else ""),
            "recent": get_topic_briefs(limit=10),
            "active_page": "feed",
        },
        status_code=200 if brief else 404,
    )


@router.get("/briefs/{brief_id}/export.md")
async def brief_export(brief_id: int):
    brief = get_topic_brief(brief_id)
    if not brief:
        return PlainTextResponse("Not found", status_code=404)
    slug = re.sub(r"[^a-z0-9]+", "-", brief["title"].lower()).strip("-")[:60] or "brief"
    return PlainTextResponse(
        render_brief(brief)["markdown"], media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="brief-{brief_id}-{slug}.md"'},
    )
