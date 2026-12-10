"""Exact 7-step decision pipeline & state transitions (Problem Statement §10)."""

from __future__ import annotations

import json
from typing import Any
import psycopg

from app.engine.feature_engine import build_facts_lookup, dhaka_hour_key, parse_ts
from app.repositories import night_watch_repo as repo
from app.rules.compiler import CompilationError, compile_ruleset
from app.rules.evaluator import collect_referenced_facts, evaluate_ruleset
from app.rules.keywords import MONEY_IN_TYPES, MONEY_TYPES

ACK_RESPONSE: dict[str, Any] = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}


def _format_fact_val(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _format_explanation(
    decision: str,
    matched_rules: list[str],
    reason_codes: list[str],
    facts: dict[str, Any],
) -> str:
    rule_part = f" by {', '.join(matched_rules)}" if matched_rules else " by default"
    reason_part = f" ({', '.join(reason_codes)})"
    if facts:
        facts_str = ", ".join(f"{k}={_format_fact_val(v)}" for k, v in facts.items())
        return f"{decision}{rule_part}{reason_part}; facts: {facts_str}."
    return f"{decision}{rule_part}{reason_part}."


def execute_event_in_turn(
    conn: psycopg.Connection,
    session: dict[str, Any],
    event: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Execute a validated, in-turn event under the session lock and return (status, body)."""
    session_id = event["session_id"]
    seq = event["seq"]
    ev_type = event["type"]

    if ev_type == "RULES_UPDATE":
        try:
            compiled = compile_ruleset(event["rules"])
        except CompilationError:
            return 422, {"error": "COMPILATION_FAILED"}
        repo.update_session_ruleset(conn, session_id, event["rules"]["version"], compiled)
        return 200, dict(ACK_RESPONSE)

    if ev_type == "ANALYST_VERDICT":
        ref_seq = event["ref_seq"]
        verdict = event["verdict"]
        ref_ev = repo.get_event(conn, session_id, ref_seq)
        if ref_ev is not None and ref_ev["response_status"] == 200:
            if verdict == "FRAUD" and ref_ev["event_type"] == "TRANSFER":
                payee = ref_ev.get("counterparty_account_id")
                if payee:
                    repo.add_confirmed_fraud_payee(conn, session_id, payee, seq)
            res = repo.get_reservation(conn, session_id, ref_seq)
            if res is not None and res["status"] == "OPEN":
                if verdict == "FRAUD":
                    repo.update_account_balance(conn, session_id, res["account_id"], int(res["amount"]))
                    repo.resolve_reservation(conn, session_id, ref_seq, "RELEASED", seq)
                else:
                    repo.resolve_reservation(conn, session_id, ref_seq, "CAPTURED", seq)
                    if res["is_internal_transfer"] and res["receiver_account_id"]:
                        repo.update_account_balance(conn, session_id, res["receiver_account_id"], int(res["amount"]))
        return 200, dict(ACK_RESPONSE)

    if ev_type not in MONEY_TYPES:
        return 200, dict(ACK_RESPONSE)

    # --- Money Event Pipeline (PS §10.2) ---
    account_id = event["account_id"]
    amount = event["amount"]

    # Step 1: Money coming in
    if ev_type in MONEY_IN_TYPES:
        bal = repo.update_account_balance(conn, session_id, account_id, amount)
        return 200, {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": bal,
            "explanation": f"APPROVE incoming {ev_type} of {amount} Taka.",
        }

    # Lock source account
    acct = repo.get_account(conn, session_id, account_id)
    avail = int(acct["available_balance"])

    # Step 2: Frozen account
    if acct["is_frozen"]:
        return 200, {
            "decision": "DECLINE",
            "reason_codes": ["ACCOUNT_FROZEN"],
            "matched_rules": [],
            "actions": [],
            "balance_after": avail,
            "explanation": "DECLINE because account is frozen (ACCOUNT_FROZEN).",
        }

    # Step 3: Funds
    if avail < amount:
        return 200, {
            "decision": "DECLINE",
            "reason_codes": ["INSUFFICIENT_FUNDS"],
            "matched_rules": [],
            "actions": [],
            "balance_after": avail,
            "explanation": f"DECLINE because available balance {avail} is less than {amount} (INSUFFICIENT_FUNDS).",
        }

    # Step 4: Rule engine
    compiled_ruleset = session["active_ruleset_json"]
    needed_facts: set[str] = set()
    for r in compiled_ruleset.get("rules", []):
        if r.get("enabled", True):
            collect_referenced_facts(r["when"], needed_facts)

    needs_history = any(
        f.startswith("f.") or f == "counterparty.mins_since_beneficiary_add"
        for f in needed_facts
    )
    history = repo.get_session_history(conn, session_id) if needs_history else []
    confirmed_fraud = (
        repo.get_confirmed_fraud_payees(conn, session_id)
        if ev_type == "TRANSFER"
        else set()
    )
    facts_lookup = build_facts_lookup(event, history, avail, confirmed_fraud, needed_facts)
    eval_res = evaluate_ruleset(compiled_ruleset, facts_lookup)

    facts_out = {k: facts_lookup.get(k, None) for k in eval_res.referenced_facts}
    decision = eval_res.decision
    reason_codes = eval_res.reason_codes
    matched_rules = eval_res.matched_rules
    should_freeze = eval_res.should_freeze

    # Step 5: Hold capacity
    d_hour = dhaka_hour_key(parse_ts(event["ts"]))
    if decision == "HOLD":
        used = repo.get_hourly_hold_count(conn, session_id, d_hour)
        if used >= int(session["hold_capacity_per_hour"]):
            decision = "APPROVE"
            reason_codes = ["HOLD_CAPACITY_EXCEEDED"]

    # Step 6: Freeze
    if decision == "DECLINE" and should_freeze:
        actions = [{"type": "FREEZE", "account_id": account_id}]
        freeze_acct = True
    else:
        actions = []
        freeze_acct = False

    # Step 7: Apply and store
    if decision == "APPROVE":
        balance_after = repo.update_account_balance(conn, session_id, account_id, -amount)
        if ev_type == "TRANSFER" and event.get("rail") == "INTERNAL":
            recv_id = event["counterparty"]["account_id"]
            if recv_id == account_id:
                balance_after = repo.update_account_balance(conn, session_id, recv_id, amount)
            else:
                repo.update_account_balance(conn, session_id, recv_id, amount)
    elif decision == "HOLD":
        balance_after = repo.update_account_balance(conn, session_id, account_id, -amount)
        repo.increment_hourly_hold_count(conn, session_id, d_hour)
        is_internal = ev_type == "TRANSFER" and event.get("rail") == "INTERNAL"
        recv_id = event["counterparty"]["account_id"] if is_internal else None
        repo.create_reservation(conn, session_id, seq, account_id, amount, is_internal, recv_id)
    else:
        balance_after = repo.update_account_balance(conn, session_id, account_id, 0, freeze=freeze_acct)

    return 200, {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": matched_rules,
        "actions": actions,
        "balance_after": balance_after,
        "facts": facts_out,
        "explanation": _format_explanation(decision, matched_rules, reason_codes, facts_out),
    }
