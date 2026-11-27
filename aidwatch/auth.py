"""
Minimal authentication with two roles.

- Visitors browse read-only (unless REQUIRE_LOGIN=1).
- Users log in with USER_USERNAME / USER_PASSWORD (default user / user) to like or dislike signals.
  Leave USER_PASSWORD empty to turn user logins off.
- The admin logs in with ADMIN_USERNAME / ADMIN_PASSWORD (default admin / admin), which also unlocks
  running ingestion, Review, Settings and the other admin pages.

The role and the user name are kept in the signed session cookie.
"""
import hmac
import os
import secrets
import logging
from typing import Optional
from urllib.parse import quote

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

logger = logging.getLogger("aidwatch.auth")

ROLES = ("admin", "user")


def session_secret() -> str:
    secret = os.getenv("SESSION_SECRET", "")
    if not secret:
        # Without a fixed secret, sessions don't survive a restart
        logger.warning("SESSION_SECRET is not set; generating a temporary one (everyone will be logged out on restart).")
        secret = secrets.token_urlsafe(32)
    return secret


def _matches(username: str, password: str, expected_user: str, expected_password: str) -> bool:
    user_ok = hmac.compare_digest(username.encode(), expected_user.encode())
    password_ok = hmac.compare_digest(password.encode(), expected_password.encode())
    return user_ok and password_ok


def user_login_enabled() -> bool:
    """USER_PASSWORD set to an empty value turns user logins off."""
    return bool(os.getenv("USER_PASSWORD", "user")) and bool(os.getenv("USER_USERNAME", "user"))


def check_credentials(username: str, password: str) -> bool:
    """True for the admin's user name and password."""
    return _matches(username, password, os.getenv("ADMIN_USERNAME", "admin"), os.getenv("ADMIN_PASSWORD", "admin"))


def authenticate(username: str, password: str) -> Optional[str]:
    """The role these credentials log in as ("admin" or "user"), or None."""
    if check_credentials(username, password):
        return "admin"
    if user_login_enabled() and _matches(username, password, os.getenv("USER_USERNAME", "user"),
                                         os.getenv("USER_PASSWORD", "user")):
        return "user"
    return None


def log_in(request: Request, username: str, role: str) -> None:
    request.session.clear()
    request.session["username"] = username
    request.session["role"] = role
    if role == "admin":
        request.session["is_admin"] = True


def is_admin(request: Request) -> bool:
    return bool(request.session.get("is_admin"))


def is_logged_in(request: Request) -> bool:
    return is_admin(request) or request.session.get("role") in ROLES


def current_username(request: Request) -> Optional[str]:
    """Who is logged in, or None for a visitor. Sessions from before roles existed are the admin's."""
    if not is_logged_in(request):
        return None
    return request.session.get("username") or os.getenv("ADMIN_USERNAME", "admin")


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
