import contextvars
import logging
import os
import threading
from datetime import datetime
from typing import Any, Dict, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from aidwatch.config import AppConfig, load_config
from aidwatch.ingest import IngestionPipeline
from aidwatch.prospects import ProspectPipeline

logger = logging.getLogger("aidwatch.scheduler")

_scheduler: Optional[BackgroundScheduler] = None
JOB_ID = "daily_aidwatch_ingestion"
# A daily run missed while the machine slept (APScheduler allows 1 second by default) still starts when it wakes,
# up to this late; runs missed together start once. Articles stay eligible for days (max_age_days), so a late run
# loses nothing. A run missed while the app itself was stopped is not caught up.
MISFIRE_GRACE_SECONDS = 12 * 3600

# Only one ingestion (manual or scheduled) may run at a time.
_run_lock = threading.Lock()
_state_lock = threading.Lock()
_current_run: Optional[Dict[str, Any]] = None
_last_run_info: dict = {"status": "IDLE", "duration_seconds": None, "items": 0}

# What Run now can start (the header's run menu): the news pipeline, Prospect Watch, or both one after the other
RUN_CHOICES = {"both": ("news", "prospects"), "news": ("news",), "prospects": ("prospects",)}


def get_scheduler_status() -> dict:
    return {
        "is_running": _run_lock.locked(),
        **_last_run_info
    }


def get_current_run() -> Optional[Dict[str, Any]]:
    """Snapshot of the in-progress run's live progress, or None when idle."""
    with _state_lock:
        if _current_run is None:
            return None
        return {**_current_run, "llm_usage": dict(_current_run.get("llm_usage", {}))}


def get_next_run_time() -> Optional[datetime]:
    if _scheduler is None or not _scheduler.running:
        return None
    job = _scheduler.get_job(JOB_ID)
    return job.next_run_time if job else None


def _update_progress(update: Dict[str, Any]) -> None:
    with _state_lock:
        if _current_run is not None:
            _current_run.update(update)


def _start_progress(triggered_by: str, job: str) -> None:
    global _current_run
    with _state_lock:
        _current_run = {
            "job": job,
            "triggered_by": triggered_by,
            "started_at": datetime.now(),
            "stage": "Starting",
            "sources_done": 0,
            "sources_total": 0,
            "candidates": 0,
            "processed": 0,
            "items_ingested": 0,
            "errors": 0,
            "current_item": None,
            "current_model": None,
            "llm_usage": {},
        }


def start_run(triggered_by: str = "manual", jobs: tuple = ("news", "prospects")) -> bool:
    """
    Start a run on a background thread. The run lock is taken before returning, so every page
    rendered from now on sees the run as in progress (no gap while the thread spins up).
    Every job asked for runs: a manual choice wins over the Prospect Watch switch in Settings.
    Returns False when a run is already in progress.
    """
    if not _run_lock.acquire(blocking=False):
        logger.warning("Ingestion job is already running.")
        return False
    try:
        _mark_started(triggered_by, jobs)
        # A fresh context: a run started from a page shown with the demo database still writes to the real one
        threading.Thread(
            target=contextvars.Context().run, args=(_run_locked, triggered_by, jobs), name="aidwatch-run", daemon=True
        ).start()
    except Exception:
        _finish()
        raise
    return True


def run_ingestion_job(triggered_by: str = "scheduled", jobs: tuple = ("news", "prospects")):
    """
    The daily scheduled run: the news pipeline, then Prospect Watch when it is enabled in Settings, under a
    single lock. Blocks until done.
    """
    if "prospects" in jobs and not load_config().prospects.enabled:
        jobs = tuple(j for j in jobs if j != "prospects")
    if not jobs:
        return
    if not _run_lock.acquire(blocking=False):
        logger.warning("Ingestion job is already running.")
        return
    _mark_started(triggered_by, jobs)
    _run_locked(triggered_by, jobs)


def _mark_started(triggered_by: str, jobs: tuple) -> None:
    _last_run_info["status"] = "RUNNING"
    _start_progress(triggered_by, jobs[0] if jobs else "news")


def _finish() -> None:
    global _current_run
    with _state_lock:
        _current_run = None
    _run_lock.release()


def _run_locked(triggered_by: str, jobs: tuple) -> None:
    """The body of a run; the caller already holds the run lock, which is released here."""
    global _last_run_info
    try:
        result: Dict[str, Any] = {}
        if "news" in jobs:
            _start_progress(triggered_by, "news")
            result = IngestionPipeline().run_pipeline(triggered_by=triggered_by, progress=_update_progress)
        if "prospects" in jobs:
            _start_progress(triggered_by, "prospects")
            result = ProspectPipeline(load_config()).run_pipeline(triggered_by=triggered_by, progress=_update_progress)
        _last_run_info = {
            "status": result.get("status", "COMPLETED"),
            "duration_seconds": result.get("duration_seconds"),
            "items": result.get("items_ingested", 0),
            "errors": result.get("errors_count", 0)
        }
    except Exception as e:
        logger.error(f"Scheduled or manual ingestion failed: {e}")
        _last_run_info = {
            "status": "FAILED",
            "error": str(e)
        }
    finally:
        _finish()

def schedule_timezone() -> str:
    """The time zone the daily run time is read in: SCHEDULE_TIMEZONE (e.g. Europe/Paris) when set, otherwise the
    server's own zone (what APScheduler uses then)."""
    configured = os.getenv("SCHEDULE_TIMEZONE", "").strip()
    if configured:
        return configured
    try:
        from tzlocal import get_localzone_name
        return get_localzone_name() or "server time"
    except Exception:
        return datetime.now().astimezone().tzname() or "server time"


def _cron(hour: int, minute: int) -> CronTrigger:
    # SCHEDULE_TIMEZONE (e.g. Europe/Paris) fixes the run time whatever the server's clock zone is
    return CronTrigger(hour=hour, minute=minute, timezone=os.getenv("SCHEDULE_TIMEZONE", "").strip() or None)


def init_scheduler(config: Optional[AppConfig] = None):
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    cfg = config or load_config()
    _scheduler = BackgroundScheduler()

    trigger = _cron(cfg.schedule.hour, cfg.schedule.minute)
    _scheduler.add_job(
        run_ingestion_job,
        trigger=trigger,
        id=JOB_ID,
        name="Daily AI&D Watch Ingestion",
        replace_existing=True,
        misfire_grace_time=MISFIRE_GRACE_SECONDS,
        coalesce=True,
    )
    _scheduler.start()
    logger.info(f"AI&D Watch background scheduler started (cron: {cfg.schedule.hour:02d}:{cfg.schedule.minute:02d}).")
    return _scheduler

def reschedule_job(config: AppConfig) -> None:
    """Update the cron trigger of the scheduled ingestion job when config changes."""
    if _scheduler is None or not _scheduler.running:
        return
        
    try:
        new_trigger = _cron(config.schedule.hour, config.schedule.minute)
        _scheduler.reschedule_job(JOB_ID, trigger=new_trigger)
        logger.info(f"Rescheduled daily ingestion to {config.schedule.hour:02d}:{config.schedule.minute:02d}.")
    except Exception as e:
        logger.error(f"Failed to reschedule job: {e}")

