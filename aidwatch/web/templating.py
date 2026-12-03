"""Jinja templates shared by every route, with the filters and globals the templates rely on."""

import json
import os
from datetime import datetime
from typing import Any, Optional

from fastapi.templating import Jinja2Templates

from aidwatch import demo_db
from aidwatch.auth import current_username, is_admin, is_logged_in
from aidwatch.config import TIER_HINTS, TIER_LABELS, format_language_keywords, format_offers, format_targets, tier_label
from aidwatch.llm.base import parse_entities
from aidwatch.db import REJECT_REASONS, get_ingestion_runs
from aidwatch.feedback import VOTE_CHOICES
from aidwatch.geography import place_keys
from aidwatch.modules import current_module, module_pages, visible_modules
from aidwatch.next_steps import NEXT_STEPS, step_keys
from aidwatch.web.context import prospects_shown
from aidwatch.prospects import country_name
from aidwatch.scheduler import get_scheduler_status, schedule_timezone
from aidwatch.share import article_path, citation, signal_path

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


def _published(value) -> Optional[datetime]:
    """A stored publication timestamp (ISO, usually UTC) as a local, naive datetime."""
    dt = _to_datetime(value)
    if dt and dt.tzinfo:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


# Where a signal's publication date came from (see parser.choose_published_date), for admins' tooltips
DATE_ORIGINS = {
    "article": "date from the article itself",
    "feed": "date from the source's feed (the article gives none)",
    "search": "date from the search engine (not confirmed by the article)",
}
# An article published this long before it was found is flagged as resurfaced
RESURFACED_AFTER_DAYS = 7


def date_origin(item: dict) -> str:
    """ " · date from the article itself · found 2026-11-20", or "" for items stored before dates were tracked."""
    parts = [DATE_ORIGINS[item["date_source"]]] if item.get("date_source") in DATE_ORIGINS else []
    if item.get("found_at"):
        parts.append(f"found {pub_date(item['found_at'])}")
    if item.get("found_via"):
        parts.append(f"via {item['found_via']}")
    return "".join(f" · {p}" for p in parts)


def resurfaced(item: dict) -> bool:
    """True when the article was published well before it was found: old news that came back."""
    if item.get("date_source") in (None, "unknown"):
        return False
    published, found = _published(item.get("published_at")), _published(item.get("found_at"))
    return bool(published and found) and (found - published).days >= RESURFACED_AFTER_DAYS


def item_day_label(item: dict) -> str:
    """Timeline heading for an item: its publication day, or "Date unknown"."""
    return "Date unknown" if item.get("date_source") == "unknown" else day_label(item.get("published_at"))


def last_feed_update() -> Optional[str]:
    """When the latest successful news run finished (Prospect Watch runs do not update the feed)."""
    for run in get_ingestion_runs(limit=20):
        if run.get("status") == "SUCCESS" and not (run.get("triggered_by") or "").startswith("prospects-"):
            return run.get("finished_at")
    return None


def toolbox_modules(admin: bool) -> list:
    """The tools this person sees (aidwatch/modules.py), for the header's switcher and the toolbox home."""
    return visible_modules(admin, prospects_shown())


def pub_date(value) -> str:
    dt = _published(value)
    return dt.strftime("%Y-%m-%d") if dt else "—"


def age(value) -> str:
    """How long ago something was published: "just now", "5h ago", "3d ago", "2mo ago"."""
    dt = _published(value)
    if not dt:
        return ""
    seconds = max((datetime.now() - dt).total_seconds(), 0)
    if seconds < 3600:
        return "just now"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    days = int(seconds // 86400)
    if days < 60:
        return f"{days}d ago"
    return f"{days // 30}mo ago"


def days_left(value) -> str:
    """Time to a deadline: "today", "tomorrow", "in 12 days", or "passed"."""
    dt = _published(value)
    if not dt:
        return ""
    days = (dt.date() - datetime.now().date()).days
    if dt < datetime.now():
        return "passed"
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"


def day_label(value) -> str:
    """Heading for a day group in the feed: "Today", "Yesterday", or e.g. "Mon 9 Nov 2026"."""
    dt = _published(value)
    if not dt:
        return "Unknown date"
    delta = (datetime.now().date() - dt.date()).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    return f"{dt:%a} {dt.day} {dt:%b %Y}"


templates.env.filters.update({
    "pub_date": pub_date,
    "age": age,
    "day_label": day_label,
    "item_day_label": item_day_label,
    "date_origin": date_origin,
    "resurfaced": resurfaced,
    "parse_json": parse_json,
    "datetime": format_datetime,
    "duration": format_duration,
    "run_duration": run_duration,
    "time_until": time_until,
    "time_since": time_since,
    "format_targets": format_targets,
    "format_offers": format_offers,
    "format_language_keywords": format_language_keywords,
    "days_left": days_left,
    "country_name": country_name,
    # Organisations a signal is about (stored as a JSON list)
    "entities": parse_entities,
    # "Title. Publisher, 18 Nov 2026. https://…", for the copy-citation button
    "citation": citation,
    # "tier_1" -> "Primary"
    "tier_label": tier_label,
    # "Luxembourg" -> "luxembourg|europe", the places a card belongs to for the static site's Place filter
    "place_keys": place_keys,
    # {"write": [...], "info": [...]} -> "write|info", the flags a card carries for the static site's filter
    "step_keys": step_keys,
})

def article_href(item: dict) -> str:
    """Where "Read the original" points: through the app, which counts the click (feedback.py); on the static site,
    which has no server, straight to the article."""
    if templates.env.globals.get("static_export"):
        return item.get("canonical_url") or ""
    return article_path(item["id"])


templates.env.globals.update({
    # Every template can check `is_admin(request)` to show or hide admin controls
    "is_admin": is_admin,
    # The Useful / Not useful buttons: key, value, icon, label (feedback.py)
    "vote_choices": VOTE_CHOICES,
    # The next-step flags: key, icon, label, hint (next_steps.py)
    "next_steps": NEXT_STEPS,
    # Users and admins: `is_logged_in(request)` shows the vote buttons, `current_username(request)` who it is
    "is_logged_in": is_logged_in,
    "current_username": current_username,
    # Live run state for the header's Run now button, so every page renders it correctly on load
    "run_status": get_scheduler_status,
    # Footer for visitors, who cannot open the Runs page
    "last_feed_update": last_feed_update,
    # Versioned asset URLs: {{ static("css/base.css") }}
    "static": static_url,
    # Permanent address of a signal: {{ signal_path(item.id) }}
    "signal_path": signal_path,
    # Link to a signal's original article, counting the click: {{ article_href(item) }}
    "article_href": article_href,
    # Why a signal was rejected: key -> label (the menu leaves out the bulk action's "low_score")
    "reject_reasons": REJECT_REASONS,
    # True only while static_site.py renders the read-only site: no server behind the pages, so no htmx calls
    "static_export": False,
    "static_note": "",   # shown in the static site's footer: what the data is
    "static_built": "",  # when the static site was built, e.g. "21 Nov 2026"
    # Source tiers as shown in the app: key -> name, key -> what it is for
    "tier_labels": TIER_LABELS,
    "tier_hints": TIER_HINTS,
    # The zone the daily run time is read in, e.g. "Europe/Luxembourg"
    "schedule_timezone": schedule_timezone,
    # Whether the Prospect Watch module is shown: its menu entry and Run now choices (Settings)
    "prospects_shown": prospects_shown,
    # The toolbox's tools (modules.py): those this person sees, the one a page belongs to, its pages
    "toolbox_modules": toolbox_modules,
    "current_module": current_module,
    "module_pages": module_pages,
    # True while this request shows the demo database instead of the real one (demo_db.py)
    "demo_database": demo_db.active,
})
