"""Runs: start an ingestion run, the header's Run now button, and the Runs page (live progress and history).
The Runs page is admin only; visitors see when the feed was last updated in the page footer."""

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.config import load_config
from aidwatch.db import get_ingestion_runs
from aidwatch.health import HISTORY_RUNS, health_summary, source_health
from aidwatch.scheduler import RUN_CHOICES, get_current_run, get_next_run_time, get_scheduler_status, start_run
from aidwatch.web.templating import templates

router = APIRouter()

HISTORY_LIMIT = 50


def _run_button(request: Request):
    return templates.TemplateResponse(
        request=request, name="partials/run_button.html", context={"status": get_scheduler_status()},
    )


def _health_context() -> dict:
    rows = source_health(load_config(), get_ingestion_runs(limit=HISTORY_RUNS))
    return {"health": rows, "health_counts": health_summary(rows)}


def _live_run_context() -> dict:
    return {"current_run": get_current_run(), "next_run_time": get_next_run_time()}


@router.post("/run", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def trigger_run(request: Request, jobs: str = Form("both")):
    """Run now: `jobs` is the run menu's choice, "both", "news" or "prospects" (both when left out)."""
    if jobs not in RUN_CHOICES:
        raise HTTPException(status_code=400, detail="Unknown run choice")
    start_run(triggered_by="manual", jobs=RUN_CHOICES[jobs])
    return _run_button(request)


@router.get("/run/status", response_class=HTMLResponse)
async def run_status(request: Request):
    return _run_button(request)


@router.get("/runs", response_class=HTMLResponse)
async def runs_page(request: Request):
    if not is_admin(request):
        return login_redirect(request)
    return templates.TemplateResponse(
        request=request,
        name="runs.html",
        context={**_live_run_context(), **_health_context(), "runs": get_ingestion_runs(limit=HISTORY_LIMIT),
                 "active_page": "runs"},
    )


@router.get("/runs/live", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def runs_live(request: Request, was_running: int = Query(0)):
    context = _live_run_context()
    response = templates.TemplateResponse(request=request, name="partials/run_live.html", context=context)
    # A run started or finished since the last poll: tell the history table to reload
    if bool(was_running) != (context["current_run"] is not None):
        response.headers["HX-Trigger"] = "runs-changed"
    return response


@router.get("/runs/history", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def runs_history(request: Request):
    return templates.TemplateResponse(
        request=request, name="partials/run_history.html", context={"runs": get_ingestion_runs(limit=HISTORY_LIMIT)},
    )


@router.get("/runs/health", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def runs_health(request: Request):
    return templates.TemplateResponse(request=request, name="partials/source_health.html", context=_health_context())
