from fastapi import APIRouter
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy import text
from sqlmodel import Session

from new.db import engine

router = APIRouter(tags=["health"])


@router.get("/api/new/health")
@router.get("/health")
async def health():
    """Public, so it reveals nothing about the host and makes no outside calls."""
    try:
        with Session(engine) as session:
            session.connection().execute(text("SELECT 1")).first()
    except Exception as e:
        logger.error("Database health check failed: {}", type(e).__name__)
        return JSONResponse({"status": "unavailable"}, 503)
    return {"status": "ok"}


@router.get("/api/new/health/live")
async def live_check():
    return {"status": "ok"}
