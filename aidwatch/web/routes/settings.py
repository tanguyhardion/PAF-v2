"""Settings (admin only): edit config.yaml from the browser."""

import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from starlette.datastructures import FormData

from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.config import (
    AppConfig,
    NewsletterConfig,
    ProspectsConfig,
    RSSSource,
    ScheduleConfig,
    SearchQuerySource,
    SourcesConfig,
    WeightsConfig,
    load_config,
    parse_countries,
    parse_offers,
    parse_targets,
    save_config,
)
from aidwatch.newsletter import parse_recipients
from aidwatch.scheduler import reschedule_job
from aidwatch.web.templating import templates

logger = logging.getLogger("aidwatch.web")
router = APIRouter()


def _lines(value: str) -> list:
    """Non-empty, trimmed lines of a textarea."""
    return [line.strip() for line in (value or "").splitlines() if line.strip()]


def config_from_form(form: FormData) -> AppConfig:
    """Build and validate an AppConfig from the Settings form. Raises on invalid input."""
    hour, minute = (int(x) for x in form.get("schedule_time", "07:00").split(":"))
    rss = [
        RSSSource(name=n, url=u, tier=t)
        for n, u, t in zip(form.getlist("rss_name[]"), form.getlist("rss_url[]"), form.getlist("rss_tier[]"))
        if n.strip() and u.strip()
    ]
    queries = [
        SearchQuerySource(name=n, query=q, tier=t, max_results=int(m))
        for n, q, t, m in zip(
            form.getlist("query_name[]"), form.getlist("query_string[]"),
            form.getlist("query_tier[]"), form.getlist("query_max[]"),
        )
        if n.strip() and q.strip()
    ]
    return AppConfig(
        schedule=ScheduleConfig(hour=hour, minute=minute),
        weights=WeightsConfig(
            relevance=float(form.get("weight_relevance", 0.50)),
            tier=float(form.get("weight_tier", 0.30)),
            recency=float(form.get("weight_recency", 0.20)),
        ),
        tiers={
            "tier_1": int(form.get("tier_1", 100)),
            "tier_2": int(form.get("tier_2", 70)),
            "tier_3": int(form.get("tier_3", 40)),
        },
        max_age_hours=int(form.get("max_age_hours") or 48),
        interest_profile=form.get("interest_profile", "").strip(),
        themes=_lines(form.get("themes", "")),
        industries=_lines(form.get("industries", "")),
        sources=SourcesConfig(rss=rss, search_queries=queries),
        prospects=ProspectsConfig(
            enabled=form.get("prospects_enabled") == "1",
            countries=parse_countries(form.get("prospects_countries", "")),
            industries=_lines(form.get("prospects_industries", "")),
            targets=parse_targets(form.get("prospects_targets", "")),
            offers=parse_offers(form.get("prospects_offers", "")),
            signal_keywords=form.get("prospects_keywords", "").strip(),
            max_results_per_query=int(form.get("prospects_max_results", 5)),
            lookback_days=int(form.get("prospects_lookback", 14)),
            min_confidence=int(form.get("prospects_min_confidence", 50)),
            retention_days=int(form.get("prospects_retention", 365)),
        ),
        newsletter=NewsletterConfig(recipients=parse_recipients(form.get("newsletter_recipients", ""))),
    )


def _settings_page(request: Request, **messages):
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"config": load_config(), "active_page": "settings", **messages},
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    if not is_admin(request):
        return login_redirect(request)
    return _settings_page(request)


@router.post("/settings", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def save_settings(request: Request):
    try:
        config = config_from_form(await request.form())
        save_config(config)
        reschedule_job(config)
    except Exception as e:
        logger.error(f"Failed to save settings: {e}")
        return _settings_page(request, error_message=str(e))
    s = config.schedule
    return _settings_page(
        request,
        success_message=f"Configuration saved. Daily ingestion rescheduled to {s.hour:02d}:{s.minute:02d}. "
                        "Backup written to config.yaml.bak.",
    )
