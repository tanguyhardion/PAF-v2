"""Feed: the filtered item list (its filters kept in the address, so a view can be shared), a signal's detail view
and its own page."""

from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from urllib.parse import quote, urlparse

from aidwatch.auth import current_username, is_admin
from aidwatch.db import (
    get_geographies, get_item_by_id, get_item_stats, get_items, get_latest_item_date, set_flag, set_vote,
)
from aidwatch.geography import place_options, places_for
from aidwatch.next_steps import NEXT_STEPS, STEP_FILTERS, STEP_KEYS, steps_for
from aidwatch.feedback import VOTES, attach_feedback, count_click, count_view
from aidwatch.stories import attach_coverage
from aidwatch.web.context import tag_options
from aidwatch.web.templating import item_day_label, parse_json, templates

router = APIRouter()

PERIODS = {"latest": "Latest day", "7d": "Last 7 days", "all": "All time"}
SCORE_THRESHOLDS = {"0": "Any", "50": "50+", "70": "70+", "85": "85+"}
# "recommended" is worked out when the feed loads (ranking.py); the others are ORDER BY clauses (db.base.ITEM_SORTS)
SORTS = {"recommended": "Recommended", "score": "Best score", "newest": "Newest first", "oldest": "Oldest first",
         "liked": "Most useful"}
DEFAULT_SORT = "recommended"
# Why the Brief button came back to the feed instead of opening a brief (see routes/briefs.py)
BRIEF_ERRORS = ("empty", "failed", "busy", "limit")
PAGE_SIZE = 50          # signals per page; "Load more" fetches the next page
DATE_SORTS = ("newest", "oldest")

# A filter left at its default is not written in the address
FILTER_DEFAULTS = {"query": "", "theme": "all", "industry": "all", "place": "all", "step": "all", "period": "latest",
                   "min_score": "0", "sort": DEFAULT_SORT, "date": ""}


def resolve_period(period: Optional[str]) -> dict:
    """Map a feed period to get_items date filters. Unknown values fall back to the latest day."""
    if period == "all":
        return {}
    if period == "7d":
        return {"date_from": (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")}
    latest = get_latest_item_date()
    return {"date": latest} if latest else {}


def feed_filters(query: Optional[str] = None, theme: Optional[str] = None, industry: Optional[str] = None,
                 period: Optional[str] = None, min_score: Optional[Any] = None, sort: Optional[str] = None,
                 date: Optional[str] = None, place: Optional[str] = None, step: Optional[str] = None) -> Dict[str, str]:
    """The feed's filters as given in an address or a form, cleaned: unknown values fall back to the defaults."""
    score = str(min_score or "0").split(".")[0]
    return {
        "query": " ".join((query or "").split())[:200],
        "theme": theme or "all",
        "industry": industry or "all",
        "place": " ".join((place or "all").split())[:60],
        "step": step if step in STEP_FILTERS else "all",
        "period": period if period in PERIODS else "latest",
        "min_score": score if score in SCORE_THRESHOLDS else "0",
        "sort": sort if sort in SORTS else DEFAULT_SORT,
        "date": (date or "").strip()[:10],
    }


def filters_query(filters: Dict[str, str], **extra: Any) -> str:
    """The query string for these filters, leaving out the defaults: "query=DORA&period=7d"."""
    pairs = [(k, v) for k, v in filters.items() if v != FILTER_DEFAULTS.get(k)]
    return urlencode(pairs + [(k, v) for k, v in extra.items() if v is not None])


def item_filters(filters: Dict[str, str]) -> Dict[str, Any]:
    """The filters as get_items / get_item_stats arguments. An explicit date wins over the period."""
    window = {"date": filters["date"]} if filters["date"] else resolve_period(filters["period"])
    return {
        "query": filters["query"] or None,
        "theme": filters["theme"],
        "industry": filters["industry"],
        "min_score": float(filters["min_score"]),
        "places": places_for(filters.get("place", "all")),
        "steps": steps_for(filters.get("step", "all")),
        "hide_rejected": True,
        "one_per_story": True,   # a story several sources covered shows once, as its lead
        **window,
    }


def describe_filters(filters: Dict[str, str]) -> str:
    """'"DORA" · Last 7 days · Regulation & Supervision', for a brief's subtitle."""
    parts = [f"“{filters['query']}”"] if filters["query"] else []
    parts.append(filters["date"] or PERIODS[filters["period"]])
    parts += [filters[k] for k in ("theme", "industry", "place") if filters.get(k, "all") != "all"]
    if filters.get("step", "all") != "all":
        parts.append(f"flagged: {STEP_FILTERS[filters['step']]}")
    if filters["min_score"] != "0":
        parts.append(f"score {SCORE_THRESHOLDS[filters['min_score']]}")
    return " · ".join(parts)


def _page(filters: Dict[str, str], offset: int, username: Optional[str] = None) -> Dict[str, Any]:
    """One page of the filtered list, plus what the template needs to offer the next one.
    `username` marks the votes this user cast, for the Useful / Not useful buttons on the cards."""
    args = item_filters(filters)
    rows = get_items(limit=PAGE_SIZE + 1, offset=offset, sort=filters["sort"], **args)
    items, has_more = attach_feedback(attach_coverage(rows[:PAGE_SIZE]), username), len(rows) > PAGE_SIZE
    # On a timeline, a page continuing the previous one does not repeat the day heading it ended on
    prev_day = None
    if offset and filters["sort"] in DATE_SORTS:
        before = get_items(limit=1, offset=offset - 1, sort=filters["sort"], **args)
        prev_day = item_day_label(before[0]) if before else None
    return {
        "items": items,
        "sort": filters["sort"],
        "offset": offset,
        "prev_day": prev_day,
        "more_url": f"/items?{filters_query(filters, offset=offset + PAGE_SIZE)}" if has_more else None,
    }


@router.get("/feed", response_class=HTMLResponse)
async def index(
    request: Request,
    query: Optional[str] = Query(None),
    theme: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    period: Optional[str] = Query(None),
    min_score: Optional[str] = Query(None),
    sort: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    place: Optional[str] = Query(None),
    step: Optional[str] = Query(None),
    brief_error: Optional[str] = Query(None),
):
    filters = feed_filters(query, theme, industry, period, min_score, sort, date, place, step)
    tags = tag_options()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            **_page(filters, 0, current_username(request)),
            "stats": get_item_stats(**item_filters(filters)),
            "filters": filters,
            "brief_error": brief_error if brief_error in BRIEF_ERRORS else None,
            "themes": tags["themes"],
            "industries": tags["industries"],
            "places": place_options(get_geographies()),
            "step_filters": STEP_FILTERS,
            "periods": PERIODS,
            "score_thresholds": SCORE_THRESHOLDS,
            "sorts": SORTS,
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
    min_score: Optional[str] = Query(None),
    period: Optional[str] = Query(None),
    sort: Optional[str] = Query(None),
    place: Optional[str] = Query(None),
    step: Optional[str] = Query(None),
    offset: int = Query(0, ge=0),
):
    filters = feed_filters(query, theme, industry, period, min_score, sort, date, place, step)
    page = _page(filters, offset, current_username(request))
    if offset:
        # "Load more": only the next cards (and the next button)
        return templates.TemplateResponse(request=request, name="partials/item_cards.html", context=page)
    # A new filter: the whole list, and the address bar shows the filters so the view can be shared or bookmarked
    qs = filters_query(filters)
    return templates.TemplateResponse(
        request=request,
        name="partials/item_list.html",
        context={**page, "stats": get_item_stats(**item_filters(filters))},
        headers={"HX-Push-Url": "/feed" + (f"?{qs}" if qs else "")},
    )


def _visible_item(request: Request, item_id: int, view: bool = False) -> Optional[dict]:
    """The signal if this viewer may see it, with its coverage and feedback. `view` counts this as a view."""
    item = get_item_by_id(item_id)
    # Rejected signals stay visible to admins only
    if not item or (item["review_status"] == "rejected" and not is_admin(request)):
        return None
    # The other sources that covered the same story (admins also see the rejected ones, to split them out)
    item = attach_coverage([item], include_rejected=is_admin(request))[0]
    if view:
        count_view(request, item_id)
    return attach_feedback([item], current_username(request))[0]


@router.get("/go/{item_id}")
async def go_to_article(request: Request, item_id: int):
    """Counts a click through to the original article (feedback.py, used by the Recommended order), then
    redirects there. Only to the signal's own stored address, and only one this viewer may see."""
    item = get_item_by_id(item_id)
    url = (item or {}).get("canonical_url") or ""
    if not item or (item["review_status"] == "rejected" and not is_admin(request))             or urlparse(url).scheme not in ("http", "https"):
        return HTMLResponse("<div class='p-4 text-red-500'>Item not found.</div>", status_code=404)
    count_click(request, item_id)
    return RedirectResponse(url, status_code=302)


@router.get("/items/{item_id}", response_class=HTMLResponse)
async def item_detail(request: Request, item_id: int):
    item = _visible_item(request, item_id, view=True)
    if not item:
        return HTMLResponse("<div class='p-4 text-red-500'>Item not found.</div>", status_code=404)
    return templates.TemplateResponse(
        request=request,
        name="partials/item_modal.html",
        context={"item": item, "breakdown": parse_json(item["score_breakdown_json"]), **tag_options()},
    )


@router.get("/signal/{item_id}", response_class=HTMLResponse)
async def signal_page(request: Request, item_id: int):
    """A signal's own page: the permanent address to share or paste into a proposal."""
    item = _visible_item(request, item_id, view=True)
    return templates.TemplateResponse(
        request=request,
        name="signal.html",
        context={
            "item": item,
            "breakdown": parse_json(item["score_breakdown_json"]) if item else {},
            "active_page": "feed",
            **tag_options(),
        },
        status_code=200 if item else 404,
    )



@router.post("/items/{item_id}/step", response_class=HTMLResponse)
async def flag_next_step(request: Request, item_id: int, step: str = Form(...)):
    """Turn one of this user's next-step flags on or off (next_steps.py): "I'd write about it", "Worth digging into",
    "I have info". Logged-in users and the admin; the answer also refreshes the signal's card when the detail view
    was opened over the feed."""
    username = current_username(request)
    if not username:
        target = "/login?next=" + quote(f"/signal/{item_id}")
        return HTMLResponse("Log in to flag a next step.", status_code=401, headers={"HX-Redirect": target})
    if step not in STEP_KEYS:
        return HTMLResponse("Unknown next step.", status_code=400)
    item = _visible_item(request, item_id)
    if not item:
        return HTMLResponse("Item not found.", status_code=404)
    set_flag(item_id, username, step, step not in item.get("my_steps", []))
    current_path = urlparse(request.headers.get("hx-current-url", "")).path
    return templates.TemplateResponse(request=request, name="partials/next_steps_response.html", context={
        "item": _visible_item(request, item_id),
        "sync_card": current_path == "/feed",
    })


@router.post("/items/{item_id}/vote", response_class=HTMLResponse)
async def vote(request: Request, item_id: int, vote: str = Form(...), place: str = Form("detail")):
    """Mark a signal Useful or Not useful (logged-in users and the admin). Voting the same way again takes the vote back.
    `place` is where the buttons were: "card" (a feed card) or the detail view, whose answer also refreshes the
    signal's card when the detail was opened over the feed."""
    username = current_username(request)
    if not username:
        # htmx follows HX-Redirect to the login page, which comes back to the signal
        target = "/login?next=" + quote(f"/signal/{item_id}")
        return HTMLResponse("Log in to vote.", status_code=401, headers={"HX-Redirect": target})
    if vote not in VOTES:
        return HTMLResponse("Unknown vote.", status_code=400)
    item = _visible_item(request, item_id)
    if not item:
        return HTMLResponse("Item not found.", status_code=404)
    chosen = VOTES[vote]
    cast = 0 if chosen and chosen == item.get("my_vote") else chosen
    set_vote(item_id, username, cast)
    current_path = urlparse(request.headers.get("hx-current-url", "")).path
    return templates.TemplateResponse(request=request, name="partials/vote_response.html", context={
        "item": _visible_item(request, item_id),
        "place": "card" if place == "card" else "detail",
        "sync_card": place != "card" and current_path == "/feed",
        # The button of a vote just cast plays its animation; taking a vote back plays none
        "just_voted": vote if cast else None,
    })
