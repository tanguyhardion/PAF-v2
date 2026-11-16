"""Overview, the home page: the LLM-written article that sums up a period, with its cited sources.
Admins can write a new one. /overview stays as an alias of / for older links."""

import threading
from typing import Optional

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aidwatch.auth import require_admin
from aidwatch.briefing import BRIEFING_PERIODS, generate_briefing, render_briefing
from aidwatch.db import get_briefing, get_briefings, get_latest_briefing
from aidwatch.web.templating import templates

router = APIRouter()

# One overview at a time: a local model is slow and a second request would only queue behind the first
_writing = threading.Lock()


@router.get("/", response_class=HTMLResponse)
@router.get("/overview", response_class=HTMLResponse)
async def overview_page(request: Request, id: Optional[int] = Query(None), error: Optional[str] = Query(None)):
    briefing = get_briefing(id) if id else get_latest_briefing()
    return templates.TemplateResponse(
        request=request,
        name="overview.html",
        context={
            "briefing": render_briefing(briefing) if briefing else None,
            "history": get_briefings(limit=20),
            "periods": BRIEFING_PERIODS,
            "error": error,
            "active_page": "overview",
        },
    )


@router.post("/overview/generate", dependencies=[Depends(require_admin)])
def write_overview(period: str = Form("latest")):
    # A plain (sync) route: FastAPI runs it in a worker thread, so the slow LLM call does not block other pages
    if not _writing.acquire(blocking=False):
        return RedirectResponse("/?error=busy", status_code=303)
    try:
        briefing = generate_briefing(period)
    except Exception:
        briefing = None
    finally:
        _writing.release()
    if not briefing:
        return RedirectResponse("/?error=failed", status_code=303)
    return RedirectResponse(f"/?id={briefing['id']}", status_code=303)
