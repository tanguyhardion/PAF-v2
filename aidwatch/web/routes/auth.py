"""Login (admin or user) and logout."""

import logging

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aidwatch.auth import authenticate, current_username, is_admin, log_in, safe_next
from aidwatch.security import LoginThrottle, client_address
from aidwatch.web.templating import templates

logger = logging.getLogger("aidwatch.web")
router = APIRouter()

# Failed logins per visitor address; replaced in tests to shorten the window
login_throttle = LoginThrottle()


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = Query("/")):
    # A user may still come here to log in as admin (an admin page sends them here)
    if is_admin(request):
        return RedirectResponse(safe_next(next), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"next": safe_next(next), "active_page": "login", "logged_in_as": current_username(request)},
    )


@router.post("/login", response_class=HTMLResponse)
async def login(request: Request, username: str = Form(""), password: str = Form(""), next: str = Form("/")):
    client = client_address(request.headers, request.client.host if request.client else "")
    wait = login_throttle.retry_after(client)
    if wait:
        error, status = f"Too many failed attempts. Try again in {max(1, round(wait / 60))} minute(s).", 429
    elif role := authenticate(username, password):
        login_throttle.reset(client)
        log_in(request, username, role)
        return RedirectResponse(safe_next(next), status_code=303)
    else:
        login_throttle.record_failure(client)
        logger.warning(f"Failed login from {client}")
        error, status = "Wrong username or password.", 401
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"next": safe_next(next), "username": username, "error": error, "active_page": "login"},
        status_code=status,
    )


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
