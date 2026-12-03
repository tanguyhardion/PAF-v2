"""The toolbox home (/): a tile per tool this person can open, with a few live figures (aidwatch/modules.py).
The Overview, the home page before, is now /overview; old "/?id=N" links are sent there."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aidwatch.auth import is_admin
from aidwatch.db import get_item_stats, get_latest_briefing, get_proposals
from aidwatch.modules import NEWS, PROSPECTS, visible_modules
from aidwatch.next_steps import STEP_KEYS
from aidwatch.web.context import prospects_shown
from aidwatch.web.routes.feed import resolve_period
from aidwatch.web.routes.prospects import _ranked_prospects, open_tenders
from aidwatch.web.templating import _published, templates

router = APIRouter()


def short_date(value) -> str:
    """"24 Nov": fits a figure box on the tile."""
    dt = _published(value)
    return f"{dt.day} {dt:%b}" if dt else "None yet"


def news_figures() -> List[tuple]:
    """This week in the feed (one per story, rejected left out, as the Feed counts them)."""
    week = {"hide_rejected": True, "one_per_story": True, **resolve_period("7d")}
    latest = get_latest_briefing()
    return [
        (get_item_stats(**week)["total"], "signals this week"),
        (get_item_stats(steps=list(STEP_KEYS), **week)["total"], "flagged for a next step"),
        (short_date(latest["created_at"]) if latest else "None yet", "last Overview"),
    ]


def prospect_figures() -> List[tuple]:
    companies = _ranked_prospects(None, None, "")   # "Not a fit" left out, as on the Prospects page
    return [
        (len(companies), "companies followed"),
        (len(get_proposals(status="draft", limit=500)), "draft proposals"),
        (len(open_tenders(companies, limit=500)), "open tenders"),
    ]


QUICK_LINKS = {
    NEWS: [("sparkles", "Overview", "/overview", False), ("newspaper", "Feed", "/feed", False),
           ("mail", "Newsletter", "/newsletters", True)],
    PROSPECTS: [("building-2", "Companies", "/prospects", True)],
}
FIGURES = {NEWS: news_figures, PROSPECTS: prospect_figures}


@router.get("/", response_class=HTMLResponse)
async def toolbox_home(request: Request, id: Optional[int] = Query(None)):
    if id is not None:
        return RedirectResponse(f"/overview?id={id}", status_code=301)   # an Overview link from before
    admin = is_admin(request)
    tiles: List[Dict[str, Any]] = []
    for module in visible_modules(admin, prospects_shown()):
        tiles.append({
            **module,
            "figures": FIGURES[module["key"]](),
            "quick": [(icon, label, href) for icon, label, href, admin_only in QUICK_LINKS[module["key"]]
                      if admin or not admin_only],
        })
    return templates.TemplateResponse(
        request=request, name="toolbox.html", context={"tiles": tiles, "active_page": "toolbox"},
    )
