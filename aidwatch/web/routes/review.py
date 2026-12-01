"""Review (admin only): every collected signal is in the feed; an admin can take one out (reject it, with a
reason) or put it back, and correct its tags and its story grouping."""

import re
from typing import Optional

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.db import (
    REVIEW_STATUSES,
    bulk_reject_below,
    get_item_by_id,
    get_items,
    get_review_counts,
    set_item_review,
    set_item_tags,
)
from aidwatch.briefing import withdraw_briefings_citing
from aidwatch.feedback import attach_feedback
from aidwatch.stories import attach_coverage, merge, split
from aidwatch.web.context import tag_options
from aidwatch.web.templating import templates

router = APIRouter()

# The Review tabs: the signals in the feed (every one not rejected) and the rejected ones
REVIEW_TABS = {"feed": "In the feed", "rejected": "Rejected"}


def tab_counts() -> dict:
    counts = get_review_counts()
    return {"feed": counts["pending"] + counts["approved"], "rejected": counts["rejected"]}


@router.get("/review", response_class=HTMLResponse)
async def review_page(request: Request, status: str = Query("feed")):
    if not is_admin(request):
        return login_redirect(request)
    if status not in REVIEW_TABS:
        status = "feed"
    filters = {"review_status": "rejected"} if status == "rejected" else {"hide_rejected": True}
    return templates.TemplateResponse(
        request=request,
        name="review.html",
        context={
            "items": attach_feedback(get_items(limit=100, sort="newest", **filters)),
            "counts": tab_counts(),
            "tabs": REVIEW_TABS,
            "current_status": status,
            "active_page": "review",
            **tag_options(),
        },
    )


@router.post("/items/{item_id}/review", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def item_review(request: Request, item_id: int, status: str = Form(...), reason: str = Form(""),
                      chip_apart: str = Form("")):
    item = get_item_by_id(item_id)
    if status not in REVIEW_STATUSES or not item:
        return HTMLResponse("Invalid item or status.", status_code=400)
    # Back in the feed is stored as "approved"; "pending" (before the approval step was dropped) means the same
    status = "approved" if status == "pending" else status
    set_item_review(item_id, status, reason or None)
    # Overviews never cite a rejected signal
    if status == "rejected" and item["review_status"] != "rejected":
        withdraw_briefings_citing(item_id)
    response = templates.TemplateResponse(
        request=request,
        name="partials/review_actions.html",
        context={"item": get_item_by_id(item_id), "oob_counts": tab_counts(), "chip_apart": bool(chip_apart)},
    )
    # Lets the feed reload its list behind an open detail view
    response.headers["HX-Trigger"] = "review-changed"
    return response


@router.post("/review/bulk", dependencies=[Depends(require_admin)])
async def review_bulk(threshold: float = Form(...)):
    """Take every signal scoring below a threshold out of the feed."""
    for item_id in bulk_reject_below(threshold):
        withdraw_briefings_citing(item_id)
    return RedirectResponse("/review", status_code=303)


def _story_block(request: Request, item_id: int, error: str = "") -> HTMLResponse:
    """The detail view's "Also covered by" block, after a merge or split; the feed behind it reloads."""
    item = get_item_by_id(item_id)
    if not item:
        return HTMLResponse("Invalid item.", status_code=400)
    response = templates.TemplateResponse(
        request=request,
        name="partials/story_coverage.html",
        context={"item": attach_coverage([item], include_rejected=True)[0], "story_error": error},
    )
    response.headers["HX-Trigger"] = "review-changed"
    return response


def parse_signal_ref(text: str) -> Optional[int]:
    """A signal given by its number or its link ("42", "https://…/signal/42"), or None."""
    match = re.search(r"(?:^|/signal/)(\d+)/?$", (text or "").strip())
    return int(match.group(1)) if match else None


@router.post("/items/{item_id}/story/merge", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def story_merge(request: Request, item_id: int, into: str = Form("")):
    """Group this signal with another one the matching missed."""
    other = parse_signal_ref(into)
    if other is None:
        return _story_block(request, item_id, "Give a signal number or its link.")
    if other == item_id or not get_item_by_id(other):
        return _story_block(request, item_id, f"No other signal #{other}.")
    merge(item_id, other)
    return _story_block(request, item_id)


@router.post("/items/{item_id}/story/split", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def story_split(request: Request, item_id: int, member: int = Form(...)):
    """Take a signal out of this signal's story (it was not the same news)."""
    item = get_item_by_id(item_id)
    target = get_item_by_id(member)
    if item and target and target.get("story_id") and target["story_id"] == item.get("story_id"):
        split(member)
    return _story_block(request, item_id)


@router.post("/items/{item_id}/tags", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def item_tags(request: Request, item_id: int, theme: str = Form(...), industry: str = Form(...)):
    item = get_item_by_id(item_id)
    options = tag_options()
    # Only the configured taxonomy is allowed, plus whatever the item already carries
    if (
        not item
        or theme not in options["themes"] + [item["theme"]]
        or industry not in options["industries"] + [item["industry"]]
    ):
        return HTMLResponse("Invalid item or tag.", status_code=400)
    set_item_tags(item_id, theme, industry)
    response = templates.TemplateResponse(
        request=request,
        name="partials/review_tags.html",
        context={"item": get_item_by_id(item_id), "saved": True, **options},
    )
    response.headers["HX-Trigger"] = "review-changed"
    return response
