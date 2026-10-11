"""
Minimal single-admin authentication.

Visitors browse read-only. Logging in with ADMIN_USERNAME / ADMIN_PASSWORD (default admin / admin)
stores a flag in the signed session cookie, which unlocks running ingestion and editing settings.
"""
import hmac
import os
import secrets
import logging
from urllib.parse import quote

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

logger = logging.getLogger("aidwatch.auth")


def session_secret() -> str:
    secret = os.getenv("SESSION_SECRET", "")
    if not secret:
        # Without a fixed secret, admin sessions don't survive a restart
        logger.warning("SESSION_SECRET is not set; generating a temporary one (admins will be logged out on restart).")
        secret = secrets.token_urlsafe(32)
    return secret


def check_credentials(username: str, password: str) -> bool:
    expected_user = os.getenv("ADMIN_USERNAME", "admin")
    expected_password = os.getenv("ADMIN_PASSWORD", "admin")
    user_ok = hmac.compare_digest(username.encode(), expected_user.encode())
    password_ok = hmac.compare_digest(password.encode(), expected_password.encode())
    return user_ok and password_ok


def is_admin(request: Request) -> bool:
    return bool(request.session.get("is_admin"))


def require_admin(request: Request) -> None:
    """Route dependency for admin-only actions."""
    if not is_admin(request):
        raise HTTPException(status_code=403, detail="Admin login required.")


def login_redirect(request: Request) -> RedirectResponse:
    return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)


def safe_next(target: str) -> str:
    """Only allow redirects back to a local path."""
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return "/"
