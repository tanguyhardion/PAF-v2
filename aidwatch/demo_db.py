"""
The demo database: sample data an admin can show instead of the real database (Settings, "Demo database").

- `demo/demo.db` is committed to the repository. It was built from a real News and Prospect Watch run into a
  fresh SQLite file (see `build_demo_db.py` in the same folder for how it was curated).
- The app never writes to that file. When the demo is switched on, it is copied to a working file
  (DEMO_WORKING_PATH, ignored by git), so reviews or edits made during a demo are thrown away the next time
  the demo is switched on.
- Only web requests see it: the request guard in web/app.py calls `use_for_request()`. Runs (manual and
  scheduled) start their own thread, which does not inherit that, so they keep writing to the real database.
"""

import logging
import os
import shutil
from contextvars import ContextVar
from pathlib import Path

logger = logging.getLogger("aidwatch.db")

DEMO_DB_PATH = Path("demo") / "demo.db"

_enabled = False
# True while handling a web request with the demo on; read by db.get_backend()
_in_demo: ContextVar[bool] = ContextVar("aidwatch_demo_db", default=False)


def working_path() -> Path:
    return Path(os.getenv("DEMO_WORKING_PATH", str(Path("demo") / "demo-working.db")))


def available() -> bool:
    return DEMO_DB_PATH.is_file()


def enabled() -> bool:
    return _enabled


def active() -> bool:
    """True when the code running now (a web request) reads and writes the demo database."""
    return _in_demo.get()


def set_enabled(on: bool, fresh: bool = False) -> bool:
    """Switch the demo on or off for the requests that follow. `fresh` starts from a new copy of the committed
    file, throwing away changes made during an earlier demo. Returns whether the demo is on: it stays off when
    the committed file is missing."""
    global _enabled
    if on and not available():
        logger.warning(f"Demo database not found at {DEMO_DB_PATH}; showing the real database.")
        on = False
    if on and (fresh or not working_path().is_file()):
        _reset_working_copy()
    if on != _enabled:
        logger.info("Demo database " + ("on: pages show sample data." if on else "off: pages show the real database."))
    _enabled = on
    return on


def use_for_request():
    """Called at the start of each web request: route its database calls to the demo when it is on.
    Returns a token for `end_request`, or None."""
    return _in_demo.set(True) if _enabled else None


def end_request(token) -> None:
    if token is not None:
        _in_demo.reset(token)


def _reset_working_copy() -> None:
    from aidwatch.db import forget_demo_backend
    target = working_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    forget_demo_backend()
    for suffix in ("", "-wal", "-shm"):
        Path(str(target) + suffix).unlink(missing_ok=True)
    shutil.copyfile(DEMO_DB_PATH, target)
