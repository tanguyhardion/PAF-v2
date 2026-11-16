"""Feed and digest: the public home page, the filtered item list, a signal's detail view and past digests."""

import html
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from aidwatch.auth import is_admin
from aidwatch.db import get_all_digests, get_digest, get_item_by_id, get_items, get_latest_item_date
from aidwatch.security import safe_markdown
from aidwatch.web.context import tag_options
from aidwatch.web.templating import parse_json, templates

router = APIRouter()

PERIODS = {"latest": "Latest day", "7d": "Last 7 days", "all": "All time"}
SCORE_THRESHOLDS = {"0": "Any", "50": "50+", "70": "70+", "85": "85+"}
SORTS = {"score": "Best score", "newest": "Newest first", "oldest": "Oldest first"}
DIGEST_EXTENSIONS = ["tables", "fenced_code"]


def resolve_period(period: Optional[str]) -> dict:
    """Map a feed period to get_items date filters. Unknown values fall back to the latest day."""
    if period == "all":
        return {}
    if period == "7d":
        return {"date_from": (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")}
    latest = get_latest_item_date()
    return {"date": latest} if latest else {}


@router.get("/feed", response_class=HTMLResponse)
async def index(request: Request):
    tags = tag_options()
    digests = get_all_digests(limit=10)
    # Today's digest if there is one, otherwise the most recent
    current = get_digest(datetime.now().strftime("%Y-%m-%d"))
    if not current and digests:
        current = get_digest(digests[0]["date"])
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "items": get_items(limit=50, hide_rejected=True, **resolve_period("latest")),
            "themes": tags["themes"],
            "industries": tags["industries"],
            "periods": PERIODS,
            "score_thresholds": SCORE_THRESHOLDS,
            "sorts": SORTS,
            "sort": "score",
            "digests": digests,
            "current_digest": current,
            "current_digest_html": safe_markdown(current["markdown_content"], DIGEST_EXTENSIONS) if current else "",
            "active_page": "feed",
        },
    )


@router.get("/items", response_class=HTMLResponse)
async def list_items(
    request: Request,
    query: Optional[str] = Query(None),
    theme: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    min_score: Optional[float] = Query(None),
    period: Optional[str] = Query(None),
    sort: Optional[str] = Query(None),
):
    # An explicit date wins; otherwise the period decides the window
    window = {"date": date} if date else resolve_period(period)
    sort = sort if sort in SORTS else "score"
    items = get_items(
        query=query, theme=theme, industry=industry, min_score=min_score,
        limit=50, hide_rejected=True, sort=sort, **window,
    )
    return templates.TemplateResponse(
        request=request, name="partials/item_list.html", context={"items": items, "sort": sort}
    )


@router.get("/items/{item_id}", response_class=HTMLResponse)
async def item_detail(request: Request, item_id: int):
    item = get_item_by_id(item_id)
    # Rejected signals stay visible to admins only
    if not item or (item["review_status"] == "rejected" and not is_admin(request)):
        return HTMLResponse("<div class='p-4 text-red-500'>Item not found.</div>", status_code=404)
    return templates.TemplateResponse(
        request=request,
        name="partials/item_modal.html",
        context={"item": item, "breakdown": parse_json(item["score_breakdown_json"]), **tag_options()},
    )


@router.get("/digest/{target_date}", response_class=HTMLResponse)
async def view_digest(request: Request, target_date: str):
    digest = get_digest(target_date)
    if not digest:
        # The date comes from the address bar: escape it before putting it in the page
        return HTMLResponse(
            f"<div class='text-gray-400 p-8 text-center italic'>No digest generated for {html.escape(target_date)}.</div>"
        )
    return templates.TemplateResponse(
        request=request,
        name="partials/digest_content.html",
        context={"digest": digest, "html_content": safe_markdown(digest["markdown_content"], DIGEST_EXTENSIONS)},
    )
