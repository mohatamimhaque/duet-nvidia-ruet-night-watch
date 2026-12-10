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
    start_mono = time.monotonic()
    base_deadline = start_mono + 6.8  # Base deadline for next_seq + 1
    hard_deadline = start_mono + 7.4  # Hard cap safely below 8s HTTP timeout
    need_wait = False
    elapsed_s = 0.0
    gap_timeout_s = 1.5
    next_seq = 0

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
    poll_attempt = 0
    while need_wait:
        extra_wait = 0.08 * max(0, seq - next_seq - 1)
        target_gap_s = gap_timeout_s + extra_wait
        seq_deadline = min(hard_deadline, base_deadline + extra_wait)
        now_mono = time.monotonic()
        time_to_gap = max(0.0, target_gap_s - elapsed_s)
        time_to_deadline = max(0.0, seq_deadline - now_mono)
        backoff = min(0.20, 0.05 * (1.25 ** poll_attempt))
        sleep_s = min(backoff, max(0.05, min(time_to_gap, time_to_deadline)))
        if time_to_gap <= 0.0 or time_to_deadline <= 0.0:
            sleep_s = 0.05
        time.sleep(sleep_s)
        poll_attempt += 1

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
                seq_deadline = min(hard_deadline, base_deadline + extra_wait)
                if elapsed_s >= gap_timeout_s + extra_wait or time.monotonic() >= seq_deadline:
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
                seq_deadline = min(hard_deadline, base_deadline + extra_wait)
                if elapsed_s >= gap_timeout_s + extra_wait or time.monotonic() >= seq_deadline:
                    status, body = execute_event_in_turn(conn, sess, payload)
                    repo.store_event(conn, session_id, seq, payload, status, body)
                    repo.advance_next_seq(conn, session_id, seq + 1)
                    return status, body
