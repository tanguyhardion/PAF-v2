"""Settings (admin only): edit config.yaml from the browser."""

import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from starlette.datastructures import FormData

from aidwatch import demo_db
from aidwatch.auth import is_admin, login_redirect, require_admin
from aidwatch.config import (
    DEFAULT_MAX_AGE_DAYS,
    OUTPUT_LANGUAGES,
    SOURCE_CATEGORIES,
    TENDER_SOURCES,
    AppConfig,
    NewsletterConfig,
    ProspectsConfig,
    RSSSource,
    ScheduleConfig,
    SearchQuerySource,
    SourcesConfig,
    TendersConfig,
    WeightsConfig,
    load_config,
    parse_countries,
    parse_cpv,
    parse_language_keywords,
    parse_offers,
    parse_targets,
    save_config,
)
from aidwatch.health import test_source
from aidwatch.newsletter import parse_recipients
from aidwatch.scheduler import reschedule_job
from aidwatch.web.templating import templates

logger = logging.getLogger("aidwatch.web")
router = APIRouter()


def _lines(value: str) -> list:
    """Non-empty, trimmed lines of a textarea."""
    return [line.strip() for line in (value or "").splitlines() if line.strip()]


def _column(form: FormData, name: str, rows: int, default: str) -> list:
    """One value per table row; missing values (a column the form did not send) take the default."""
    values = form.getlist(name)
    return values + [default] * (rows - len(values))


def _days(value: str):
    """A source's max age field: a number of days, or None (empty) for the default."""
    value = (value or "").strip()
    return int(value) if value else None


def config_from_form(form: FormData) -> AppConfig:
    """Build and validate an AppConfig from the Settings form. Raises on invalid input."""
    hour, minute = (int(x) for x in form.get("schedule_time", "07:00").split(":"))
    names, urls, tiers = form.getlist("rss_name[]"), form.getlist("rss_url[]"), form.getlist("rss_tier[]")
    # Columns added later default per row, so a form without them (an older page) still saves
    categories = _column(form, "rss_category[]", len(names), "")
    rss_on = _column(form, "rss_enabled[]", len(names), "1")
    rss_age = _column(form, "rss_max_age[]", len(names), "")
    rss = [
        RSSSource(name=n.strip(), url=u.strip(), tier=t, category=c if c in SOURCE_CATEGORIES else "", enabled=on != "0",
                  max_age_days=_days(age))
        for n, u, t, c, on, age in zip(names, urls, tiers, categories, rss_on, rss_age)
        if n.strip() and u.strip()
    ]
    q_names = form.getlist("query_name[]")
    q_on = _column(form, "query_enabled[]", len(q_names), "1")
    q_age = _column(form, "query_max_age[]", len(q_names), "")
    queries = [
        SearchQuerySource(name=n.strip(), query=q.strip(), tier=t, max_results=int(m), enabled=on != "0",
                          max_age_days=_days(age))
        for n, q, t, m, on, age in zip(
            q_names, form.getlist("query_string[]"),
            form.getlist("query_tier[]"), form.getlist("query_max[]"), q_on, q_age,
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
        max_age_days=int(form.get("max_age_days") or DEFAULT_MAX_AGE_DAYS),
        interest_profile=form.get("interest_profile", "").strip(),
        output_language=form.get("output_language") if form.get("output_language") in OUTPUT_LANGUAGES else "English",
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
            keywords_by_language=parse_language_keywords(form.get("prospects_keywords_lang", "")),
            exclude=_lines(form.get("prospects_exclude", "")),
            tenders=TendersConfig(
                enabled=form.get("tenders_enabled") == "1",
                sources=[s for s in form.getlist("tenders_sources[]") if s in TENDER_SOURCES],
                cpv=parse_cpv(form.get("tenders_cpv", "")),
                keywords=form.get("tenders_keywords", "").strip(),
                max_results=int(form.get("tenders_max_results") or 20),
            ),
            max_results_per_query=int(form.get("prospects_max_results", 5)),
            lookback_days=int(form.get("prospects_lookback", 14)),
            min_confidence=int(form.get("prospects_min_confidence", 50)),
            retention_days=int(form.get("prospects_retention", 365)),
        ),
        newsletter=NewsletterConfig(recipients=parse_recipients(form.get("newsletter_recipients", ""))),
        demo_database=form.get("demo_database") == "1",
        show_prospects=form.get("show_prospects") == "1",
    )


def _settings_page(request: Request, **messages):
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"config": load_config(), "categories": SOURCE_CATEGORIES, "tender_sources": TENDER_SOURCES,
                 "output_languages": OUTPUT_LANGUAGES,
                 "active_page": "settings", **messages},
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
    # Switching the demo on starts from a fresh copy of the sample data; pages from the next one on use it
    was_on = demo_db.enabled()
    demo_on = demo_db.set_enabled(config.demo_database, fresh=config.demo_database and not was_on)
    s = config.schedule
    message = (f"Configuration saved. Daily ingestion rescheduled to {s.hour:02d}:{s.minute:02d}. "
               "Backup written to config.yaml.bak.")
    if demo_on != was_on:
        message += " Pages now show the demo database." if demo_on else " Pages now show the real database."
    elif config.demo_database and not demo_on:
        message += f" The demo database ({demo_db.DEMO_DB_PATH}) is missing, so pages still show the real database."
    return _settings_page(request, success_message=message)


@router.post("/settings/sources/test", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def settings_test_source(
    request: Request,
    kind: str = Form("feed"),
    rss_name: str = Form("", alias="rss_name[]"),
    rss_url: str = Form("", alias="rss_url[]"),
    query_name: str = Form("", alias="query_name[]"),
    query_string: str = Form("", alias="query_string[]"),
    query_max: str = Form("5", alias="query_max[]"),
):
    """Fetch one source now, as a run would (no AI, nothing stored). A plain (sync) route: it waits on the network."""
    if kind == "search":
        result = test_source(load_config(), "search", query_name.strip() or "Test", query_string.strip(),
                             max_results=int(query_max or 5) if (query_max or "5").isdigit() else 5)
    else:
        result = test_source(load_config(), "feed", rss_name.strip() or "Test", rss_url.strip())
    return templates.TemplateResponse(request=request, name="partials/source_test.html", context={"result": result})


@router.post("/settings/tenders/test", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
async def settings_test_tenders(request: Request):
    """Read one tender source now with the values in the Settings form (no AI, nothing stored)."""
    from starlette.concurrency import run_in_threadpool
    from aidwatch.tenders import test_tender_source

    form = await request.form()
    source = form.get("source", "")
    if source not in TENDER_SOURCES:
        return HTMLResponse("Unknown source.", status_code=400)
    lookback = form.get("prospects_lookback", "14")
    result = await run_in_threadpool(
        test_tender_source, source, parse_countries(form.get("prospects_countries", "")),
        parse_cpv(form.get("tenders_cpv", "")), form.get("tenders_keywords", "").strip(),
        int(lookback) if str(lookback).isdigit() else 14,
    )
    return templates.TemplateResponse(request=request, name="partials/source_test.html", context={"result": result})
