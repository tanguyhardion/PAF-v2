"""Review workflow (admin only): approve or reject signals and correct their tags."""

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.db import (
    REVIEW_STATUSES,
    bulk_review_pending,
    get_item_by_id,
    get_items,
    get_review_counts,
    set_item_review,
    set_item_tags,
)
from aidwatch.briefing import withdraw_briefings_citing
from aidwatch.digest import refresh_digest
from aidwatch.web.context import tag_options
from aidwatch.web.templating import templates

router = APIRouter()

# Bulk actions on the pending queue: value -> label shown in the dropdown
BULK_ACTIONS = {
    "reject_below": "Reject pending scoring below",
    "approve_from": "Approve pending scoring at least",
}


@router.get("/review", response_class=HTMLResponse)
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
            "bulk_actions": BULK_ACTIONS,
            "active_page": "review",
            **tag_options(),
        },
    )


@router.post("/items/{item_id}/review", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def item_review(request: Request, item_id: int, status: str = Form(...), chip_apart: str = Form("")):
    item = get_item_by_id(item_id)
    if status not in REVIEW_STATUSES or not item:
        return HTMLResponse("Invalid item or status.", status_code=400)
    set_item_review(item_id, status)
    # A rejection (or its undo) changes which signals belong in that day's digest
    if "rejected" in (status, item["review_status"]):
        refresh_digest(item["ingested_date"])
    # Published overviews only cite approved signals
    if item["review_status"] == "approved" and status != "approved":
        withdraw_briefings_citing(item_id)
    response = templates.TemplateResponse(
        request=request,
        name="partials/review_actions.html",
        context={"item": get_item_by_id(item_id), "oob_counts": get_review_counts(), "chip_apart": bool(chip_apart)},
    )
    # Lets the feed reload its list behind an open detail view
    response.headers["HX-Trigger"] = "review-changed"
    return response


@router.post("/review/bulk", dependencies=[Depends(require_admin)])
async def review_bulk(action: str = Form(...), threshold: float = Form(...)):
    """Reject pending signals below a score, or approve those at or above it."""
    if action == "reject_below":
        # Rejections change which signals belong in those days' digests
        for date in bulk_review_pending("rejected", below=threshold):
            refresh_digest(date)
    elif action == "approve_from":
        bulk_review_pending("approved", at_least=threshold)
    else:
        return HTMLResponse("Unknown bulk action.", status_code=400)
    return RedirectResponse("/review", status_code=303)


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
    refresh_digest(item["ingested_date"])  # the digest groups signals by theme
    response = templates.TemplateResponse(
        request=request,
        name="partials/review_tags.html",
        context={"item": get_item_by_id(item_id), "saved": True, **options},
    )
    response.headers["HX-Trigger"] = "review-changed"
    return response
