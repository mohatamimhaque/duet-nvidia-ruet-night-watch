"""Strict event request validator producing exact 400 error codes (PS §7, §8.4)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from app.rules.keywords import DECISIONS, EVENT_TYPES, REASON_CODES

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
_ENTRY_MODES = {"ONLINE", "POS"}
_VERDICTS = {"FRAUD", "LEGIT"}
_SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
_AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}


class ApiValidationError(Exception):
    """Error mapped to HTTP 400 / 409 / 422 with {"error": code}."""

    def __init__(self, status_code: int, error_code: str) -> None:
        self.status_code = status_code
        self.error_code = error_code
        super().__init__(error_code)


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _require_fields(obj: dict[str, Any], fields: list[str], allow_null: set[str] | None = None) -> None:
    allow_null = allow_null or set()
    for f in fields:
        if f not in obj:
            raise ApiValidationError(400, "MISSING_FIELD")
        if obj[f] is None and f not in allow_null:
            raise ApiValidationError(400, "MISSING_FIELD")


def _validate_ts(val: Any) -> None:
    if not isinstance(val, str) or not _TS_RE.match(val):
        raise ApiValidationError(400, "INVALID_FIELD")
    try:
        datetime.fromisoformat(val)
    except ValueError as exc:
        raise ApiValidationError(400, "INVALID_FIELD") from exc


def _validate_str(val: Any, non_empty: bool = True) -> None:
    if not isinstance(val, str) or (non_empty and not val):
        raise ApiValidationError(400, "INVALID_FIELD")


def _validate_customer(cust: Any) -> None:
    if not isinstance(cust, dict):
        raise ApiValidationError(400, "INVALID_FIELD")
    _require_fields(
        cust,
        ["id", "segment", "age_band", "account_age_days", "last_active_days", "avg_monthly_out", "home_geo"],
    )
    _validate_str(cust["id"])
    _validate_str(cust["home_geo"])
    if cust["segment"] not in _SEGMENTS:
        raise ApiValidationError(400, "INVALID_FIELD")
    if cust["age_band"] not in _AGE_BANDS:
        raise ApiValidationError(400, "INVALID_FIELD")
    for int_f in ("account_age_days", "last_active_days", "avg_monthly_out"):
        if not _is_int(cust[int_f]) or cust[int_f] < 0:
            raise ApiValidationError(400, "INVALID_FIELD")


def _validate_ruleset_obj(rules: Any) -> None:
    if not isinstance(rules, dict):
        raise ApiValidationError(400, "INVALID_FIELD")
    _require_fields(rules, ["version", "default", "rules"])
    _validate_str(rules["version"])
    default = rules["default"]
    if not isinstance(default, dict):
        raise ApiValidationError(400, "INVALID_FIELD")
    _require_fields(default, ["decision", "reason"])
    if default["decision"] not in DECISIONS or default["reason"] not in REASON_CODES:
        raise ApiValidationError(400, "INVALID_FIELD")
    if not isinstance(rules["rules"], list):
        raise ApiValidationError(400, "INVALID_FIELD")
    for r in rules["rules"]:
        if not isinstance(r, dict):
            raise ApiValidationError(400, "INVALID_FIELD")
        _require_fields(r, ["id", "priority", "enabled", "text"])
        _validate_str(r["id"])
        if not _is_int(r["priority"]):
            raise ApiValidationError(400, "INVALID_FIELD")
        if not isinstance(r["enabled"], bool):
            raise ApiValidationError(400, "INVALID_FIELD")
        if not isinstance(r["text"], str):
            raise ApiValidationError(400, "INVALID_FIELD")


def validate_event_payload(payload: Any) -> None:
    """Validate incoming JSON object against Night Watch Request Schema (PS §7)."""
    if not isinstance(payload, dict):
        raise ApiValidationError(400, "MALFORMED_JSON")

    _require_fields(payload, ["session_id", "seq", "type", "ts", "received_at"])
    _validate_str(payload["session_id"])
    if not _is_int(payload["seq"]) or payload["seq"] < 1:
        raise ApiValidationError(400, "INVALID_FIELD")

    ev_type = payload["type"]
    if not isinstance(ev_type, str):
        raise ApiValidationError(400, "INVALID_FIELD")
    if ev_type not in EVENT_TYPES:
        raise ApiValidationError(400, "UNKNOWN_TYPE")

    _validate_ts(payload["ts"])
    _validate_ts(payload["received_at"])

    if ev_type == "SESSION_START":
        _require_fields(payload, ["config"])
        cfg = payload["config"]
        if not isinstance(cfg, dict):
            raise ApiValidationError(400, "INVALID_FIELD")
        _require_fields(cfg, ["night_start", "night_end", "hold_capacity_per_hour", "gap_timeout_ms", "accounts", "rules"])
        _validate_ts(cfg["night_start"])
        _validate_ts(cfg["night_end"])
        if not _is_int(cfg["hold_capacity_per_hour"]) or cfg["hold_capacity_per_hour"] < 0:
            raise ApiValidationError(400, "INVALID_FIELD")
        if not _is_int(cfg["gap_timeout_ms"]) or cfg["gap_timeout_ms"] < 0:
            raise ApiValidationError(400, "INVALID_FIELD")
        if not isinstance(cfg["accounts"], list):
            raise ApiValidationError(400, "INVALID_FIELD")
        for acc in cfg["accounts"]:
            if not isinstance(acc, dict):
                raise ApiValidationError(400, "INVALID_FIELD")
            _require_fields(acc, ["account_id", "customer_id", "balance"])
            _validate_str(acc["account_id"])
            _validate_str(acc["customer_id"])
            if not _is_int(acc["balance"]) or acc["balance"] < 0:
                raise ApiValidationError(400, "INVALID_FIELD")
        _validate_ruleset_obj(cfg["rules"])
        return

    if ev_type == "SESSION_END":
        return

    if ev_type == "RULES_UPDATE":
        _require_fields(payload, ["rules"])
        _validate_ruleset_obj(payload["rules"])
        return

    if ev_type == "ANALYST_VERDICT":
        _require_fields(payload, ["ref_seq", "verdict"])
        if not _is_int(payload["ref_seq"]) or payload["ref_seq"] < 1:
            raise ApiValidationError(400, "INVALID_FIELD")
        if payload["verdict"] not in _VERDICTS:
            raise ApiValidationError(400, "INVALID_FIELD")
        return

    # All remaining events require customer
    _require_fields(payload, ["customer"])
    _validate_customer(payload["customer"])

    if ev_type == "SIM_SWAP":
        return

    if ev_type == "LOGIN":
        _require_fields(payload, ["device_id", "geo", "success"])
        _validate_str(payload["device_id"])
        _validate_str(payload["geo"])
        if not isinstance(payload["success"], bool):
            raise ApiValidationError(400, "INVALID_FIELD")
        return

    if ev_type == "DEVICE_CHANGE":
        _require_fields(payload, ["old_device_id", "new_device_id"])
        _validate_str(payload["old_device_id"])
        _validate_str(payload["new_device_id"])
        return

    if ev_type == "PASSWORD_RESET":
        _require_fields(payload, ["device_id", "method"])
        _validate_str(payload["device_id"])
        _validate_str(payload["method"])
        return

    if ev_type == "BENEFICIARY_ADD":
        _require_fields(payload, ["beneficiary"])
        ben = payload["beneficiary"]
        if not isinstance(ben, dict):
            raise ApiValidationError(400, "INVALID_FIELD")
        _require_fields(ben, ["account_id", "bank", "name"])
        _validate_str(ben["account_id"])
        _validate_str(ben["bank"])
        _validate_str(ben["name"])
        return

    # Money events
    _require_fields(payload, ["account_id", "amount"])
    _validate_str(payload["account_id"])
    if not _is_int(payload["amount"]) or payload["amount"] <= 0:
        raise ApiValidationError(400, "INVALID_FIELD")

    if ev_type == "SALARY_CREDIT":
        _require_fields(payload, ["source"])
        _validate_str(payload["source"])
    elif ev_type == "REMITTANCE_IN":
        _require_fields(payload, ["source_country"])
        _validate_str(payload["source_country"])
    elif ev_type == "BILL_PAY":
        _require_fields(payload, ["biller_category"])
        _validate_str(payload["biller_category"])
    elif ev_type == "MFS_CASHOUT":
        _require_fields(payload, ["agent_id", "geo"])
        _validate_str(payload["agent_id"])
        _validate_str(payload["geo"])
        if "memo" in payload and payload["memo"] is not None and not isinstance(payload["memo"], str):
            raise ApiValidationError(400, "INVALID_FIELD")
    elif ev_type == "CARD_TXN":
        _require_fields(payload, ["card_id", "merchant", "entry_mode"])
        _validate_str(payload["card_id"])
        if payload["entry_mode"] not in _ENTRY_MODES:
            raise ApiValidationError(400, "INVALID_FIELD")
        merch = payload["merchant"]
        if not isinstance(merch, dict):
            raise ApiValidationError(400, "INVALID_FIELD")
        _require_fields(merch, ["id", "category", "country"])
        _validate_str(merch["id"])
        _validate_str(merch["category"])
        _validate_str(merch["country"])
    elif ev_type == "TRANSFER":
        _require_fields(payload, ["rail", "device_id", "geo", "counterparty"])
        if payload["rail"] not in _RAILS:
            raise ApiValidationError(400, "INVALID_FIELD")
        _validate_str(payload["device_id"])
        _validate_str(payload["geo"])
        if "memo" in payload and payload["memo"] is not None and not isinstance(payload["memo"], str):
            raise ApiValidationError(400, "INVALID_FIELD")
        cp = payload["counterparty"]
        if not isinstance(cp, dict):
            raise ApiValidationError(400, "INVALID_FIELD")
        _require_fields(cp, ["account_id", "bank", "name", "first_seen"], allow_null={"first_seen"})
        _validate_str(cp["account_id"])
        _validate_str(cp["bank"])
        _validate_str(cp["name"])
        if cp["first_seen"] is not None:
            if not isinstance(cp["first_seen"], str) or not _DATE_RE.match(cp["first_seen"]):
                raise ApiValidationError(400, "INVALID_FIELD")
            try:
                date.fromisoformat(cp["first_seen"])
            except ValueError as exc:
                raise ApiValidationError(400, "INVALID_FIELD") from exc
