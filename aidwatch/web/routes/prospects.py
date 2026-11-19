"""Prospect Watch (admin only): prospect pipeline data stays internal, so every page and action needs a login."""

from typing import Optional

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.config import load_config
from aidwatch.db import delete_company, get_proposal, get_proposals, get_prospects, get_signals, set_proposal_status
from aidwatch.prospects import country_name, heat_score
from aidwatch.scheduler import get_scheduler_status, start_run
from aidwatch.web.templating import parse_json, templates

router = APIRouter()

PROPOSAL_STATUSES = ("draft", "approved", "discarded")


def _filter_options(prospects_config) -> dict:
    """Country and industry dropdown options: configured ones plus those of the watched companies."""
    targets = prospects_config.targets
    countries = sorted(set(prospects_config.countries) | {t.country for t in targets if t.country})
    industries = sorted(set(prospects_config.industries) | {t.industry for t in targets if t.industry})
    return {
        "country_options": [("", "All")] + [(c, country_name(c)) for c in countries],
        "industry_options": [("", "All")] + [(i, i) for i in industries],
    }


def proposal_markdown_text(p: dict, sources: list) -> str:
    """A proposal as a Markdown brief, with its cited sources in citation order."""
    lines = [
        f"# {p['title']}",
        f"**{p['company']}** · {p['industry'] or ''} · {country_name(p['country']) if p['country'] else ''}",
        "",
        "## Need", p["need"], "",
        "## Proposed project", p["project"], "",
        "## Why now", p["why_now"], "",
        "## Indicative scope", p["scope"] or "", "",
        "## First-contact angle", p["contact_angle"] or "", "",
        f"_Matched service line: {p['matched_offer'] or 'None'} · confidence {p['confidence']}/100 · "
        f"AI-drafted ({p['llm_model']}), to be reviewed before use._",
        "",
        "## Sources",
    ]
    lines += [f"{i}. [{s['title']}]({s['source_url']})" for i, s in enumerate(sources, start=1)]
    return "\n".join(lines)


@router.get("/prospects", response_class=HTMLResponse)
async def prospects_page(
    request: Request,
    country: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    status: str = Query("draft"),
):
    if not is_admin(request):
        return login_redirect(request)
    config = load_config().prospects
    prospects = get_prospects(country=country or None, industry=industry or None)
    for p in prospects:
        p["heat"] = heat_score(p)
    prospects.sort(key=lambda p: p["heat"], reverse=True)
    proposals = get_proposals(status=status if status in PROPOSAL_STATUSES else None, limit=100)
    if country:
        proposals = [p for p in proposals if p["country"] == country]
    if industry:
        proposals = [p for p in proposals if p["industry"] == industry]
    return templates.TemplateResponse(
        request=request,
        name="prospects.html",
        context={
            "config": config,
            "prospects": prospects,
            "proposals": proposals,
            "filters": {"country": country or "", "industry": industry or "", "status": status},
            "statuses": PROPOSAL_STATUSES + ("all",),
            "status": get_scheduler_status(),
            "active_page": "prospects",
            **_filter_options(config),
        },
    )


@router.get("/prospects/company/{key}", response_class=HTMLResponse)
async def prospect_detail(request: Request, key: str):
    if not is_admin(request):
        return login_redirect(request)
    signals = get_signals(company_key=key, limit=200)
    if not signals:
        return RedirectResponse("/prospects", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="prospect_detail.html",
        context={
            "company": signals[0],
            "signals": signals,
            "proposals": get_proposals(company_key=key, limit=50),
            "active_page": "prospects",
        },
    )


@router.post("/prospects/company/{key}/delete", dependencies=[Depends(require_admin)])
async def prospect_delete(key: str):
    delete_company(key)
    return RedirectResponse("/prospects", status_code=303)


@router.post("/prospects/run", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def prospects_run(request: Request):
    start_run(triggered_by="manual", jobs=("prospects",))
    return HTMLResponse(
        '<span class="chip chip-brand">Prospect Watch started · follow it on <a class="underline" href="/runs">Runs</a></span>'
    )


@router.post("/proposals/{proposal_id}/status", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def proposal_status(request: Request, proposal_id: int, status: str = Form(...)):
    if status not in PROPOSAL_STATUSES or not get_proposal(proposal_id):
        return HTMLResponse("Invalid proposal or status.", status_code=400)
    set_proposal_status(proposal_id, status)
    return templates.TemplateResponse(
        request=request, name="partials/proposal_card.html", context={"p": get_proposal(proposal_id)},
    )


@router.get("/proposals/{proposal_id}.md", dependencies=[Depends(require_admin)])
async def proposal_markdown(proposal_id: int):
    p = get_proposal(proposal_id)
    if not p:
        return PlainTextResponse("Not found", status_code=404)
    # Keep the order the signals were cited in ([1], [2], ...)
    by_id = {s["id"]: s for s in get_signals(company_key=p["company_key"], limit=500)}
    sources = [by_id[i] for i in parse_json(p["signal_ids"] or "[]") if i in by_id]
    filename = f"proposal-{p['company_key']}-{p['id']}.md"
    return PlainTextResponse(
        proposal_markdown_text(p, sources),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
