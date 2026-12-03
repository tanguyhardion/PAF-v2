"""The FastAPI application: startup, request guard, sessions, static files and the routers."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from aidwatch import demo_db
from aidwatch.auth import is_logged_in, login_redirect, session_secret
from aidwatch.config import load_config
from aidwatch.db import init_db, mark_interrupted_runs
from aidwatch.feedback import remember_visitor
from aidwatch.scheduler import init_scheduler
from aidwatch.security import (
    SECURITY_HEADERS,
    allowed_origin_hosts,
    check_production_settings,
    cookie_https_only,
    is_same_origin,
    login_required_for_all,
)
from aidwatch.web.routes import ROUTERS

logger = logging.getLogger("aidwatch.web")

# Reachable without logging in, even when REQUIRE_LOGIN is set
OPEN_PATHS = ("/login", "/logout", "/healthz", "/static/")
# Not pages: no visitor key is given there (load balancers' checks, files)
UNTRACKED_PATHS = ("/healthz", "/static/")
SESSION_MAX_AGE = 12 * 3600


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_production_settings()
    init_db()
    # Runs still marked RUNNING belong to a previous process that stopped mid-run
    interrupted = mark_interrupted_runs()
    if interrupted:
        logger.warning(f"Marked {interrupted} unfinished ingestion run(s) as INTERRUPTED.")
    try:
        demo_db.set_enabled(load_config().demo_database)
    except Exception as e:
        logger.warning(f"Could not read the demo database setting: {e}")
    try:
        init_scheduler()
    except Exception as e:
        logger.warning(f"Could not start background scheduler: {e}")
    yield


def create_app() -> FastAPI:
    # The interactive API docs are not needed and would list every route to visitors
    app = FastAPI(title="AI & Data Watch", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    allowed_hosts = allowed_origin_hosts()

    @app.middleware("http")
    async def guard_requests(request: Request, call_next):
        """Refuse cross-site form posts, optionally require a login for every page, add security headers."""
        path = request.url.path
        if request.method not in ("GET", "HEAD", "OPTIONS") and not is_same_origin(request.headers, allowed_hosts):
            logger.warning(f"Refused cross-site {request.method} {path}")
            return PlainTextResponse("Cross-site request refused.", status_code=403)
        if login_required_for_all() and not is_logged_in(request) and not path.startswith(OPEN_PATHS):
            if request.headers.get("hx-request"):
                return PlainTextResponse("Login required.", status_code=401, headers={"HX-Redirect": "/login"})
            return login_redirect(request)
        # A visitor's key for views and clicks, given on the first page and counted once it comes back (feedback.py)
        if request.method == "GET" and not path.startswith(UNTRACKED_PATHS):
            remember_visitor(request)
        # With the demo database on, this request reads and writes the sample data (demo_db.py)
        demo_token = demo_db.use_for_request()
        try:
            response = await call_next(request)
        finally:
            demo_db.end_request(demo_token)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    # Added after guard_requests so the session is loaded before the guard reads it
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret(),
        same_site="lax",
        https_only=cookie_https_only(),
        max_age=SESSION_MAX_AGE,
    )
    app.mount("/static", StaticFiles(directory="static"), name="static")
    for router in ROUTERS:
        app.include_router(router)
    return app
