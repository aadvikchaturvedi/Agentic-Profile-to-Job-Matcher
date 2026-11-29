import asyncio
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger

from app.utils.logging_config import setup_logging
from new.auth import CLIENT_ID_HEADER
from new.config import settings
from new.db import init_db
from new.data_lifecycle import fail_interrupted_runs, purge_forever
from new.middleware import BodyLimitMiddleware, SecurityHeadersMiddleware
from new.redis_client import close_redis, init_redis
from new.api.runs import router as new_runs_router
from new.api.health import router as new_health_router
from new.api.ws import router as new_ws_router
from new.api.resumes import router as new_resumes_router
from new.api.me import router as me_router
from new.api.privacy import router as privacy_router
from new.tasks import task_manager


@asynccontextmanager
async def lifespan(application: FastAPI):
    init_db()
    fail_interrupted_runs()
    purge = asyncio.create_task(purge_forever())
    # Optional Redis: falls back to the in-memory limiter and gate when off.
    await task_manager.enable_redis_queue(await init_redis())
    yield
    purge.cancel()
    await task_manager.cleanup()
    await close_redis()


setup_logging()

ON_FLY = bool(os.getenv("FLY_APP_NAME"))

app = FastAPI(
    title="Agentic Profile-to-Job Matcher + Multi-Agent Job Extractor",
    version="1.0.0",
    description="Multi-agent pipeline for resume parsing, job fetching, scoring, and reporting.",
    # No public API docs in production.
    docs_url=None if ON_FLY else "/docs",
    redoc_url=None,
    openapi_url=None if ON_FLY else "/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(BodyLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", CLIENT_ID_HEADER],
    expose_headers=["Retry-After"],
)
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"status": "error", "detail": exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.opt(exception=True).error("Unhandled exception", path=request.url.path)
    return JSONResponse(
        status_code=500,
        content={"status": "error", "detail": "Internal server error"},
    )


app.include_router(new_runs_router)
app.include_router(new_health_router)
app.include_router(new_ws_router)
app.include_router(new_resumes_router)
app.include_router(me_router)
app.include_router(privacy_router)

logger.info("Application started")
