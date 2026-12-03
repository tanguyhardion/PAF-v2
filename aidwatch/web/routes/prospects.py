"""Prospect Watch (admin only): prospect pipeline data stays internal, so every page and action needs a login.
While the module is hidden (Settings, "Show in the toolbox"), every route here answers 404."""

import csv
import html
import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from markupsafe import Markup

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.citations import link_citations
from aidwatch.config import load_config
from aidwatch.db import (
    delete_company, get_company_followup, get_proposal, get_proposals, get_prospects, get_signals,
    get_signals_by_ids, set_company_followup, set_proposal_status,
)
from aidwatch.prospects import country_name, heat_score
from aidwatch.scheduler import get_scheduler_status, start_run
from aidwatch.web.context import require_prospects_shown
from aidwatch.web.templating import parse_json, templates

router = APIRouter(dependencies=[Depends(require_prospects_shown)])

PROPOSAL_STATUSES = ("draft", "approved", "discarded")
# Where the team stands with a company. No stage recorded reads as the first one
STAGES = ("New", "Qualified", "Contacted", "Meeting", "Proposal sent", "Won", "Lost")
NOT_A_FIT = "not_a_fit"
# Proposal fields that may cite signals as [n]
CITED_FIELDS = ("need", "project", "why_now", "scope", "contact_angle")


def with_citations(proposals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each proposal plus its cited signals (`sources`, in [n] order) and its fields with [n] linked (`cited`)."""
    ids = {i for p in proposals for i in parse_json(p.get("signal_ids") or "[]") or []}
    by_id = {s["id"]: s for s in get_signals_by_ids(sorted(ids))}
    for p in proposals:
        signals = [by_id[i] for i in parse_json(p.get("signal_ids") or "[]") or [] if i in by_id]
        p["sources"] = [{"n": n, "url": s["source_url"], "title": s["title"], "source": s.get("source_name") or "",
                         "signal_type": s.get("signal_type"), "deadline": s.get("deadline")}
                        for n, s in enumerate(signals, start=1)]
        p["cited"] = {f: Markup(link_citations(html.escape(p.get(f) or "", quote=False), p["sources"]))
                      for f in CITED_FIELDS}
    return proposals


def _matches_stage(prospect: Dict[str, Any], stage: str) -> bool:
    """No stage filter: every company except those marked not a fit. Otherwise that stage, or not a fit."""
    if stage == NOT_A_FIT:
        return bool(prospect.get("not_a_fit"))
    if prospect.get("not_a_fit"):
        return False
    return not stage or (prospect.get("stage") or STAGES[0]) == stage


def _ranked_prospects(country: Optional[str], industry: Optional[str], stage: str) -> List[Dict[str, Any]]:
    prospects = [p for p in get_prospects(country=country or None, industry=industry or None)
                 if _matches_stage(p, stage)]
    for p in prospects:
        p["heat"] = heat_score(p)
    prospects.sort(key=lambda p: p["heat"], reverse=True)
    return prospects


def open_tenders(prospects_rows: List[Dict[str, Any]], limit: int = 8) -> List[Dict[str, Any]]:
    """Tender signals whose deadline has not passed, soonest deadline first, for the shown companies."""
    keys = {p["company_key"] for p in prospects_rows}
    now = datetime.now(timezone.utc).isoformat()
    tenders = [s for s in get_signals(limit=500) if s.get("signal_type") == "tender" and s["company_key"] in keys
               and (not s.get("deadline") or s["deadline"] >= now)]
    tenders.sort(key=lambda s: s.get("deadline") or "9999")
    return tenders[:limit]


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
    stage: str = Query(""),
    status: str = Query("draft"),
):
    if not is_admin(request):
        return login_redirect(request)
    config = load_config().prospects
    stage = stage if stage in STAGES or stage == NOT_A_FIT else ""
    prospects = _ranked_prospects(country, industry, stage)
    shown = {p["company_key"] for p in prospects}
    proposals = [p for p in get_proposals(status=status if status in PROPOSAL_STATUSES else None, limit=100)
                 if p["company_key"] in shown]
    return templates.TemplateResponse(
        request=request,
        name="prospects.html",
        context={
            "config": config,
            "prospects": prospects,
            "proposals": with_citations(proposals),
            "tenders": open_tenders(prospects),
            "filters": {"country": country or "", "industry": industry or "", "stage": stage, "status": status},
            "statuses": PROPOSAL_STATUSES + ("all",),
            "stage_options": [("", "All but not a fit")] + [(s, s) for s in STAGES] + [(NOT_A_FIT, "Not a fit")],
            "status": get_scheduler_status(),
            "active_page": "prospects",
            **_filter_options(config),
        },
    )


CSV_COLUMNS = ["Company", "Industry", "Country", "Watched", "Heat", "Signals", "Top confidence", "Last signal",
               "Stage", "Owner", "Not a fit", "Notes", "Open drafts", "Latest proposal", "Link"]


def _csv_cell(value: Any) -> str:
    """A cell a spreadsheet will not run as a formula (company names and notes come from news and people)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/prospects.csv", dependencies=[Depends(require_admin)])
async def prospects_csv(
    request: Request,
    country: Optional[str] = Query(None),
    industry: Optional[str] = Query(None),
    stage: str = Query(""),
):
    """The companies shown with these filters, with the team's follow-up, for a spreadsheet or a CRM import."""
    stage = stage if stage in STAGES or stage == NOT_A_FIT else ""
    base = str(request.base_url).rstrip("/")
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for p in _ranked_prospects(country, industry, stage):
        writer.writerow([_csv_cell(v) for v in (
            p["company"], p.get("industry") or "", country_name(p["country"]) if p.get("country") else "",
            "yes" if p.get("is_target") else "", p["heat"], p["signal_count"], p["top_confidence"],
            str(p.get("last_signal_at") or "")[:10], p.get("stage") or STAGES[0], p.get("owner") or "",
            "yes" if p.get("not_a_fit") else "", p.get("notes") or "", p.get("draft_count") or 0,
            p.get("latest_proposal") or "", f"{base}/prospects/company/{p['company_key']}",
        )])
    filename = f"prospects-{datetime.now():%Y-%m-%d}.csv"
    # With a byte order mark, Excel reads accented names correctly
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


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
            "proposals": with_citations(get_proposals(company_key=key, limit=50)),
            "followup": get_company_followup(key) or {},
            "stages": STAGES,
            "active_page": "prospects",
        },
    )


@router.post("/prospects/company/{key}/followup", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def prospect_followup(
    request: Request,
    key: str,
    owner: str = Form(""),
    stage: str = Form(STAGES[0]),
    notes: str = Form(""),
    not_a_fit: str = Form(""),
):
    """Save who owns the company, where it stands, notes, and whether it is not a fit (no more proposals then)."""
    if not get_signals(company_key=key, limit=1):
        return HTMLResponse("Unknown company.", status_code=404)
    set_company_followup(key, " ".join(owner.split())[:80], stage if stage in STAGES else STAGES[0],
                         notes.strip()[:4000], not_a_fit == "1")
    return templates.TemplateResponse(
        request=request, name="partials/prospect_followup.html",
        context={"key": key, "followup": get_company_followup(key), "stages": STAGES, "saved": True},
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
        request=request, name="partials/proposal_card.html", context={"p": with_citations([get_proposal(proposal_id)])[0]},
    )


@router.get("/proposals/{proposal_id}.md", dependencies=[Depends(require_admin)])
async def proposal_markdown(proposal_id: int):
    p = get_proposal(proposal_id)
    if not p:
        return PlainTextResponse("Not found", status_code=404)
    # Keep the order the signals were cited in ([1], [2], ...)
    ids = parse_json(p["signal_ids"] or "[]") or []
    by_id = {s["id"]: s for s in get_signals_by_ids(ids)}
    sources = [by_id[i] for i in ids if i in by_id]
    filename = f"proposal-{p['company_key']}-{p['id']}.md"
    return PlainTextResponse(
        proposal_markdown_text(p, sources),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
