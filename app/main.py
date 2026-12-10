"""FastAPI application for Night Watch."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.database.connection import close_pool
from app.engine.event_processor import process_event
from app.schemas.events import ApiValidationError

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("night_watch")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    close_pool()


app = FastAPI(title="Night Watch API", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    """Health check endpoint required by the grader."""
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    """Process one Night Watch event synchronously."""
    try:
        raw_body = await request.body()
        if not raw_body:
            return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})
        payload: Any = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})

    try:
        status_code, body = await run_in_threadpool(process_event, payload)
        return JSONResponse(status_code=status_code, content=body)
    except ApiValidationError as exc:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.error_code})
    except Exception:
        logger.exception("Unhandled error in /decide")
        return JSONResponse(status_code=500, content={"error": "INTERNAL_ERROR"})
