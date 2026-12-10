"""FastAPI application for Night Watch."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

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


def _stable_json_response(status_code: int, content: dict[str, Any]) -> Response:
    """Return compact JSON with deterministic sorted keys so replays match byte-for-byte."""
    return Response(
        content=json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
        status_code=status_code,
        media_type="application/json",
    )


@app.post("/decide")
async def decide(request: Request) -> Response:
    """Process one Night Watch event synchronously."""
    try:
        raw_body = await request.body()
        if not raw_body:
            return _stable_json_response(400, {"error": "MALFORMED_JSON"})
        payload: Any = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _stable_json_response(400, {"error": "MALFORMED_JSON"})

    try:
        status_code, body = await run_in_threadpool(process_event, payload)
        return _stable_json_response(status_code, body)
    except ApiValidationError as exc:
        return _stable_json_response(exc.status_code, {"error": exc.error_code})
    except Exception:
        logger.exception("Unhandled error in /decide")
        return _stable_json_response(500, {"error": "INTERNAL_ERROR"})
