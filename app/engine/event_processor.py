"""Event ordering, gap timeout, idempotency, and session orchestration."""

from __future__ import annotations

import json
import time
from typing import Any

from app.database.connection import transaction
from app.engine.decision_engine import ACK_RESPONSE, execute_event_in_turn
from app.repositories import night_watch_repo as repo
from app.rules.compiler import CompilationError, compile_ruleset
from app.rules.keywords import MONEY_TYPES
from app.schemas.events import ApiValidationError, validate_event_payload


def _canonical(obj: dict[str, Any]) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _check_idempotency(existing: dict[str, Any], payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if _canonical(existing["payload_json"]) != _canonical(payload):
        raise ApiValidationError(409, "PAYLOAD_MISMATCH")
    return int(existing["response_status"]), existing["response_json"]


def _handle_session_start(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    session_id = payload["session_id"]
    if payload["seq"] != 1:
        raise ApiValidationError(400, "INVALID_FIELD")

    cfg = payload["config"]
    rules_cfg = cfg["rules"]

    with transaction() as conn:
        existing_sess = repo.get_session(conn, session_id, for_update=True)
        if existing_sess is not None:
            existing_ev = repo.get_event(conn, session_id, 1)
            if existing_ev is not None:
                return _check_idempotency(existing_ev, payload)
            raise ApiValidationError(409, "PAYLOAD_MISMATCH")

        try:
            compiled = compile_ruleset(rules_cfg)
            status, body = 200, dict(ACK_RESPONSE)
        except CompilationError:
            compiled = {
                "version": rules_cfg["version"],
                "default": rules_cfg["default"],
                "rules": [],
            }
            status, body = 422, {"error": "COMPILATION_FAILED"}

        repo.create_session(
            conn=conn,
            session_id=session_id,
            night_start=cfg["night_start"],
            night_end=cfg["night_end"],
            hold_capacity_per_hour=cfg["hold_capacity_per_hour"],
            gap_timeout_ms=cfg["gap_timeout_ms"],
            active_ruleset_version=rules_cfg["version"],
            active_ruleset_json=compiled,
        )
        repo.create_accounts(conn, session_id, cfg["accounts"])
        repo.store_event(conn, session_id, 1, payload, status, body)
        return status, body


def process_event(payload: Any) -> tuple[int, dict[str, Any]]:
    """Validate, order, deduplicate, and execute one incoming /decide event."""
    validate_event_payload(payload)
    ev_type = payload["type"]

    if ev_type == "SESSION_START":
        return _handle_session_start(payload)

    session_id = payload["session_id"]
    seq = payload["seq"]

    # Fast-path: single locked transaction for validation, idempotency, and in-turn execution
    deadline = time.monotonic() + 7.2  # Stay safely below 8s HTTP timeout
    need_wait = False
    elapsed_s = 0.0
    gap_timeout_s = 1.5

    with transaction() as conn:
        sess = repo.get_session(conn, session_id, for_update=True)
        if sess is None:
            raise ApiValidationError(400, "UNKNOWN_SESSION")

        if ev_type in MONEY_TYPES:
            if not repo.account_exists(conn, session_id, payload["account_id"]):
                raise ApiValidationError(400, "UNKNOWN_ACCOUNT")
            if ev_type == "TRANSFER" and payload["rail"] == "INTERNAL":
                if not repo.account_exists(conn, session_id, payload["counterparty"]["account_id"]):
                    raise ApiValidationError(400, "UNKNOWN_ACCOUNT")

        next_seq = int(sess["next_seq"])
        gap_timeout_s = float(sess["gap_timeout_ms"]) / 1000.0

        if seq < next_seq:
            existing_ev = repo.get_event(conn, session_id, seq)
            if existing_ev is not None:
                return _check_idempotency(existing_ev, payload)
            raise ApiValidationError(409, "STALE_SEQ")

        if seq == next_seq:
            status, body = execute_event_in_turn(conn, sess, payload)
            repo.store_event(conn, session_id, seq, payload, status, body)
            repo.advance_next_seq(conn, session_id, seq + 1)
            return status, body

        # seq > next_seq: register gap wait and release lock
        elapsed_s = repo.ensure_gap_wait(conn, session_id, next_seq)
        need_wait = True

    # Ordering & gap-wait loop (only entered when seq > next_seq)
    while need_wait:
        remaining = max(0.02, min(0.05, gap_timeout_s - elapsed_s))
        time.sleep(remaining)

        with transaction() as conn:
            sess = repo.get_session(conn, session_id, for_update=False)
            if sess is None:
                raise ApiValidationError(400, "UNKNOWN_SESSION")

            next_seq = int(sess["next_seq"])
            gap_timeout_s = float(sess["gap_timeout_ms"]) / 1000.0

            if seq < next_seq:
                existing_ev = repo.get_event(conn, session_id, seq)
                if existing_ev is not None:
                    return _check_idempotency(existing_ev, payload)
                raise ApiValidationError(409, "STALE_SEQ")

            should_try_lock = seq == next_seq
            elapsed_s = 0.0
            if seq > next_seq:
                elapsed_s = repo.ensure_gap_wait(conn, session_id, next_seq)
                extra_wait = 0.08 * max(0, seq - next_seq - 1)
                if elapsed_s >= gap_timeout_s + extra_wait or time.monotonic() >= deadline:
                    should_try_lock = True

        if should_try_lock:
            with transaction() as conn:
                sess = repo.get_session(conn, session_id, for_update=True)
                if sess is None:
                    raise ApiValidationError(400, "UNKNOWN_SESSION")

                next_seq = int(sess["next_seq"])
                gap_timeout_s = float(sess["gap_timeout_ms"]) / 1000.0

                if seq < next_seq:
                    existing_ev = repo.get_event(conn, session_id, seq)
                    if existing_ev is not None:
                        return _check_idempotency(existing_ev, payload)
                    raise ApiValidationError(409, "STALE_SEQ")

                if seq == next_seq:
                    status, body = execute_event_in_turn(conn, sess, payload)
                    repo.store_event(conn, session_id, seq, payload, status, body)
                    repo.advance_next_seq(conn, session_id, seq + 1)
                    return status, body

                elapsed_s = repo.ensure_gap_wait(conn, session_id, next_seq)
                extra_wait = 0.08 * max(0, seq - next_seq - 1)
                if elapsed_s >= gap_timeout_s + extra_wait or time.monotonic() >= deadline:
                    status, body = execute_event_in_turn(conn, sess, payload)
                    repo.store_event(conn, session_id, seq, payload, status, body)
                    repo.advance_next_seq(conn, session_id, seq + 1)
                    return status, body
