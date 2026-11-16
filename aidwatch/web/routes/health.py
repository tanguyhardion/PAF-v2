"""Health check for load balancers and container orchestrators."""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from aidwatch.db import get_review_counts

logger = logging.getLogger("aidwatch.web")
router = APIRouter()


@router.get("/healthz")
async def healthz():
    """The app is up and the database answers."""
    try:
        get_review_counts()
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return JSONResponse({"status": "error"}, status_code=503)
    return {"status": "ok"}
