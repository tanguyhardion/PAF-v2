"""Overview, News Watch's first page: the LLM-written article that sums up a period, with its cited sources.
Admins write one from the signals in the feed (a draft), check it and publish it; visitors only see published ones.
It was the home page before the toolbox; old "/?id=N" links are redirected here (routes/toolbox.py)."""

import threading
from typing import Optional

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aidwatch.auth import is_admin, require_admin
from aidwatch.briefing import (
    BRIEFING_PERIODS, generate_briefing, publish_briefing, render_briefing, unpublish_briefing,
)
from aidwatch.db import get_briefing, get_briefings, get_latest_briefing
from aidwatch.web.templating import templates

router = APIRouter()

# One overview at a time: a local model is slow and a second request would only queue behind the first
_writing = threading.Lock()


@router.get("/overview", response_class=HTMLResponse)
async def overview_page(request: Request, id: Optional[int] = Query(None), error: Optional[str] = Query(None)):
    admin = is_admin(request)
    briefing = get_briefing(id) if id else None
    # Drafts and withdrawn overviews are for admins only
    if briefing and not admin and not is_published(briefing):
        briefing = None
    briefing = briefing or get_latest_briefing()
    # A newer overview waiting to be checked and published
    newest = get_latest_briefing(published_only=False) if admin else None
    waiting = newest if newest and newest.get("status") == "draft" and (not briefing or newest["id"] != briefing["id"]) else None
    return templates.TemplateResponse(
        request=request,
        name="overview.html",
        context={
            "briefing": render_briefing(briefing) if briefing else None,
            "waiting_draft": waiting,
            "history": get_briefings(limit=20, published_only=not admin),
            "periods": BRIEFING_PERIODS,
            "error": error,
            "active_page": "overview",
        },
    )


def is_published(briefing: dict) -> bool:
    return briefing.get("status") in (None, "published")


@router.post("/overview/{briefing_id}/publish", dependencies=[Depends(require_admin)])
async def overview_publish(briefing_id: int):
    if not publish_briefing(briefing_id):
        return RedirectResponse(f"/overview?id={briefing_id}&error=unpublishable", status_code=303)
    return RedirectResponse(f"/overview?id={briefing_id}", status_code=303)


@router.post("/overview/{briefing_id}/unpublish", dependencies=[Depends(require_admin)])
async def overview_unpublish(briefing_id: int):
    if get_briefing(briefing_id):
        unpublish_briefing(briefing_id)
    return RedirectResponse(f"/overview?id={briefing_id}", status_code=303)


@router.post("/overview/generate", dependencies=[Depends(require_admin)])
def write_overview(period: str = Form("7d")):
    # A plain (sync) route: FastAPI runs it in a worker thread, so the slow LLM call does not block other pages
    if not _writing.acquire(blocking=False):
        return RedirectResponse("/overview?error=busy", status_code=303)
    try:
        briefing = generate_briefing(period)
    except Exception:
        briefing = None
    finally:
        _writing.release()
    if not briefing:
        return RedirectResponse("/overview?error=failed", status_code=303)
    return RedirectResponse(f"/overview?id={briefing['id']}", status_code=303)
