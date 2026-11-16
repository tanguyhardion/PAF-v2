"""Jinja templates shared by every route, with the filters and globals the templates rely on."""

import json
import os
from datetime import datetime
from typing import Any, Optional

from fastapi.templating import Jinja2Templates

from aidwatch.auth import is_admin
from aidwatch.config import format_offers, format_targets
from aidwatch.db import get_review_counts
from aidwatch.prospects import country_name
from aidwatch.scheduler import get_scheduler_status

templates = Jinja2Templates(directory="templates")

STATIC_DIR = "static"


def static_url(path: str) -> str:
    """URL of a file in static/ with a version stamp, so browsers fetch it again whenever it changes."""
    try:
        version = int(os.path.getmtime(os.path.join(STATIC_DIR, path)))
    except OSError:
        return f"/static/{path}"
    return f"/static/{path}?v={version}"


def parse_json(value: Optional[str]) -> Any:
    try:
        return json.loads(value)
    except Exception:
        return {}


def _to_datetime(value) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def format_datetime(value) -> str:
    dt = _to_datetime(value)
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "—"


def format_duration(seconds) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def run_duration(run: dict) -> str:
    start, end = _to_datetime(run.get("started_at")), _to_datetime(run.get("finished_at"))
    if not start or not end:
        return "—"
    return format_duration((end - start).total_seconds())


def time_until(value) -> str:
    dt = _to_datetime(value)
    if not dt:
        return ""
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    seconds = (dt - now).total_seconds()
    return "now" if seconds <= 0 else "in " + format_duration(seconds)


def time_since(value) -> str:
    dt = _to_datetime(value)
    if not dt:
        return ""
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    return format_duration(max((now - dt).total_seconds(), 0))


templates.env.filters.update({
    "parse_json": parse_json,
    "datetime": format_datetime,
    "duration": format_duration,
    "run_duration": run_duration,
    "time_until": time_until,
    "time_since": time_since,
    "format_targets": format_targets,
    "format_offers": format_offers,
    "country_name": country_name,
})

templates.env.globals.update({
    # Every template can check `is_admin(request)` to show or hide admin controls
    "is_admin": is_admin,
    # Pending count for the Review badge in the header (admins only)
    "pending_review_count": lambda: get_review_counts()["pending"],
    # Live run state for the header's Run now button, so every page renders it correctly on load
    "run_status": get_scheduler_status,
    # Versioned asset URLs: {{ static("css/base.css") }}
    "static": static_url,
})
