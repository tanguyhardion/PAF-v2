import logging
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from aidwatch.config import AppConfig, load_config
from aidwatch.ingest import IngestionPipeline

logger = logging.getLogger("aidwatch.scheduler")

_scheduler: Optional[BackgroundScheduler] = None
_is_running_manual: bool = False
_last_run_info: dict = {"status": "IDLE", "last_run_time": None, "items": 0}

def get_scheduler_status() -> dict:
    global _is_running_manual, _last_run_info
    return {
        "is_running": _is_running_manual,
        **_last_run_info
    }

def run_ingestion_job():
    global _is_running_manual, _last_run_info
    if _is_running_manual:
        logger.warning("Ingestion job is already running.")
        return

    _is_running_manual = True
    _last_run_info["status"] = "RUNNING"
    try:
        pipeline = IngestionPipeline()
        result = pipeline.run_pipeline()
        _last_run_info = {
            "status": "COMPLETED",
            "last_run_time": result.get("duration_seconds"),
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
        _is_running_manual = False

def init_scheduler(config: Optional[AppConfig] = None):
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    cfg = config or load_config()
    _scheduler = BackgroundScheduler()

    trigger = CronTrigger(hour=cfg.schedule.hour, minute=cfg.schedule.minute)
    _scheduler.add_job(
        run_ingestion_job,
        trigger=trigger,
        id="daily_aidwatch_ingestion",
        name="Daily AI&D Watch Ingestion",
        replace_existing=True
    )
    _scheduler.start()
    logger.info(f"AI&D Watch background scheduler started (cron: {cfg.schedule.hour:02d}:{cfg.schedule.minute:02d}).")
    return _scheduler

def reschedule_job(config: AppConfig) -> None:
    """Update the cron trigger of the scheduled ingestion job when config changes."""
    global _scheduler
    if _scheduler is None or not _scheduler.running:
        return
        
    try:
        new_trigger = CronTrigger(hour=config.schedule.hour, minute=config.schedule.minute)
        _scheduler.reschedule_job("daily_aidwatch_ingestion", trigger=new_trigger)
        logger.info(f"Rescheduled daily ingestion to {config.schedule.hour:02d}:{config.schedule.minute:02d}.")
    except Exception as e:
        logger.error(f"Failed to reschedule job: {e}")

