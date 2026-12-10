"""Deterministic natural-language rule compiler (Rule Language §1.7 & §2)."""

from __future__ import annotations

import re
from typing import Any


class CompilationError(Exception):
    """Raised when a ruleset or rule text cannot be compiled (HTTP 422)."""


_REASON_PHRASES: list[tuple[str, str]] = [
    (r"as an account takeover", "ACCOUNT_TAKEOVER"),
    (r"as mule activity", "MULE_ACTIVITY"),
    (r"as a social engineering scam", "SOCIAL_ENGINEERING_SCAM"),
    (r"as card testing", "CARD_TESTING"),
    (r"as a dormant reactivation", "DORMANT_REACTIVATION"),
    (r"with no fraud reason", "NONE"),
]

_EVENT_TYPE_PHRASES: list[tuple[str, str]] = [
    (r"an? incoming remittance|remittance in", "REMITTANCE_IN"),
    (r"a salary credit|salary credit", "SALARY_CREDIT"),
    (r"an? mfs cash-?out|mfs cash-?out", "MFS_CASHOUT"),
    (r"a card payment|card payment", "CARD_TXN"),
    (r"a bill payment|bill payment", "BILL_PAY"),
    (r"a transfer|transfer", "TRANSFER"),
    (r"a device change|device change", "DEVICE_CHANGE"),
    (r"a sim swap|sim swap", "SIM_SWAP"),
    (r"a password reset|password reset", "PASSWORD_RESET"),
    (r"a beneficiary add|beneficiary add", "BENEFICIARY_ADD"),
    (r"an analyst verdict|analyst verdict", "ANALYST_VERDICT"),
    (r"a login|login", "LOGIN"),
]

_SEGMENT_PHRASES: list[tuple[str, str]] = [
    (r"\bstudent\b", "STUDENT"),
    (r"\bsalaried\b", "SALARIED"),
    (r"\bbusiness\b", "BUSINESS"),
    (r"\belderly\b", "ELDERLY"),
    (r"\bexpat[_\s]+family\b|\bexpat family\b", "EXPAT_FAMILY"),
    (r"\bgeneral\b", "GENERAL"),
]

_AGE_BAND_PHRASES: list[tuple[str, str]] = [
    (r"18\s*[-–to]+\s*25|aged 18 to 25", "18-25"),
    (r"26\s*[-–to]+\s*35|aged 26 to 35", "26-35"),
    (r"36\s*[-–to]+\s*45|aged 36 to 45", "36-45"),
    (r"46\s*[-–to]+\s*59|aged 46 to 59", "46-59"),
    (r"60\+|aged 60 or more|60 or older", "60+"),
]

_RAIL_PHRASES: list[tuple[str, str]] = [
    (r"\bnpsb\b", "NPSB"),
    (r"\bbeftn\b", "BEFTN"),
    (r"\brtgs\b", "RTGS"),
    (r"\binternal\b", "INTERNAL"),
]

_ENTRY_MODE_PHRASES: list[tuple[str, str]] = [
    (r"\bonline\b", "ONLINE"),
    (r"\bpos\b|point of sale", "POS"),
]

_VERDICT_PHRASES: list[tuple[str, str]] = [
    (r"\bfraud\b", "FRAUD"),
    (r"\blegit\b", "LEGIT"),
]


def _protect_quotes(text: str) -> tuple[str, list[str]]:
    """Replace double-quoted strings with __Q0__, __Q1__, ... preserving exact contents."""
    quotes: list[str] = []

    def _repl(m: re.Match[str]) -> str:
        idx = len(quotes)
        quotes.append(m.group(1))
        return f"__Q{idx}__"

    protected = re.sub(r'"([^"]*)"', _repl, text)
    return protected, quotes


def _restore_value(token: str, quotes: list[str]) -> Any:
    """Parse a scalar token (quoted string, number, bool, null, or enum)."""
    t = token.strip().rstrip(".,;:")
    m_q = re.fullmatch(r"__Q(\d+)__", t)
    if m_q:
        return quotes[int(m_q.group(1))]

    # Explicit type wrapper: "the number 1", "the string __Q0__"
    m_num = re.fullmatch(r"(?:the\s+)?number\s+(-?\d+)", t, re.IGNORECASE)
    if m_num:
        return int(m_num.group(1))
    m_str = re.fullmatch(r"(?:the\s+)?string\s+__Q(\d+)__", t, re.IGNORECASE)
    if m_str:
        return quotes[int(m_str.group(1))]

    low = t.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None

    m_int = re.fullmatch(r"(-?\d+)(?:\s*(?:taka|minutes?|mins?|days?|hours?|%))?", low)
    if m_int:
        return int(m_int.group(1))

    # Enum matching
    for pat, val in _RAIL_PHRASES + _ENTRY_MODE_PHRASES + _VERDICT_PHRASES + _SEGMENT_PHRASES + _AGE_BAND_PHRASES:
        if re.search(pat, low):
            return val
    for pat, val in _EVENT_TYPE_PHRASES:
        if re.fullmatch(pat, low):
            return val

    return t


def _parse_list_items(text: str, quotes: list[str]) -> list[Any]:
    """Parse a comma/and-separated list of values."""
    cleaned = text.strip().rstrip(".")
    if re.search(r"empty list", cleaned, re.IGNORECASE):
        return []
    # Split on commas or ' and ' / ' or '
    parts = re.split(r"\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+", cleaned)
    return [_restore_value(p, quotes) for p in parts if p.strip()]


def _extract_outcome(text: str) -> tuple[str, dict[str, Any], bool]:
    """Extract (condition_text, then_dict, stop_bool) from full rule text."""
    work = text.strip()

    # 1. Extract stop flag
    stop_flag: bool | None = None
    m_stop_true = re.search(
        r"(?:,?\s*(?:and|then|once that matches,?)\s*)?(?:don't|do not)\s+check\s+any\s+further\s+rules\.?",
        work,
        re.IGNORECASE,
    )
    m_stop_false = re.search(
        r"(?:,?\s*(?:and|then)\s*)?keep\s+checking\s+the\s+rest\.?",
        work,
        re.IGNORECASE,
    )
    if m_stop_true:
        stop_flag = True
        work = (work[: m_stop_true.start()] + " " + work[m_stop_true.end() :]).strip()
    elif m_stop_false:
        stop_flag = False
        work = (work[: m_stop_false.start()] + " " + work[m_stop_false.end() :]).strip()
    else:
        raise CompilationError(f"Missing stop instruction in rule: {text}")

    # 2. Extract freeze flag
    freeze_flag = False
    m_freeze = re.search(r",?\s*(?:and\s+)?freeze\s+the\s+account\b", work, re.IGNORECASE)
    if m_freeze:
        freeze_flag = True
        work = (work[: m_freeze.start()] + " " + work[m_freeze.end() :]).strip()

    # 3. Extract decision
    decision: str | None = None
    m_dec = re.search(
        r"\b(approve|hold|decline)\s+it(?:\s+for\s+the\s+analysts)?\b",
        work,
        re.IGNORECASE,
    )
    if m_dec:
        decision = m_dec.group(1).upper()
        dec_start, dec_end = m_dec.start(), m_dec.end()
    else:
        raise CompilationError(f"Missing decision in rule: {text}")

    # 4. Extract reason
    reason: str | None = None
    for pat, code in _REASON_PHRASES:
        m_r = re.search(pat, work, re.IGNORECASE)
        if m_r:
            reason = code
            work = (work[: m_r.start()] + " " + work[m_r.end() :]).strip()
            break
    if reason is None:
        raise CompilationError(f"Missing reason in rule: {text}")

    # Remove decision phrase
    work = re.sub(
        r"\b(approve|hold|decline)\s+it(?:\s+for\s+the\s+analysts)?\b",
        "",
        work,
        count=1,
        flags=re.IGNORECASE,
    ).strip()

    # Clean up outcome/condition separators:
    # Case A: "If <cond>, then <outcome>" or "When <cond>, <outcome>"
    # Case B: "<outcome> when <cond>" or "<outcome> if <cond>"
    work = re.sub(r"^[\s,;.:]+|[\s,;.:]+$", "", work)
    work = re.sub(r"^(?:then|when|if)\s+", "", work, flags=re.IGNORECASE)
    work = re.sub(r",?\s*(?:then|when|if)\s*$", "", work, flags=re.IGNORECASE)
    work = re.sub(r"^(?:when|if)\s+", "", work, flags=re.IGNORECASE)
    work = work.strip(" ,;.")

    then_obj: dict[str, Any] = {"decision": decision, "reason": reason}
    if decision == "DECLINE" and freeze_flag:
        then_obj["freeze"] = True

    return work, then_obj, stop_flag


def _split_top_level(text: str, sep_pattern: str) -> list[str]:
    """Split text on sep_pattern only when not inside parentheses or 'either..or' / 'both..and'."""
    # Simple depth tracking for parentheses and 'either'/'both'
    tokens = re.split(f"({sep_pattern})", text, flags=re.IGNORECASE)
    if len(tokens) == 1:
        return [text]
    parts: list[str] = []
    buf = ""
    depth = 0
    for i, tok in enumerate(tokens):
        if i % 2 == 0:
            depth += tok.count("(") - tok.count(")")
            # Count nested either/both vs or/and
            depth += len(re.findall(r"\b(?:either|both)\b", tok, re.IGNORECASE))
            buf += tok
        else:
            if depth <= 0:
                parts.append(buf.strip())
                buf = ""
                depth = 0
            else:
                depth = max(0, depth - 1)
                buf += tok
    if buf.strip():
        parts.append(buf.strip())
    return parts if len(parts) > 1 else [text]


def _resolve_fact_from_lhs(lhs: str, quotes: list[str], window_mins: int | None = None) -> str:
    """Map an English phrase describing a fact/feature to its exact Keyword Table name."""
    s = lhs.lower().strip()

    # Direct built-in facts
    if "sim" in s and "swap" in s:
        return "f.mins_since_sim_swap"
    if "device change" in s or "changed device" in s:
        if "new device" in s or "latest" in s and "device" in s and "minutes" not in s:
            return "f.new_device"
        return "f.mins_since_device_change"
    if "password reset" in s or "reset their password" in s or "reset method" in s:
        if "method" in s:
            return "f.last_reset_method"
        return "f.mins_since_reset"
    if "failed" in s and ("login" in s or "log in" in s):
        if "device" in s and ("30" in s or window_mins == 30):
            return "f.dev_fail_30m"
        if "minutes ago" in s or "minutes since" in s or "since" in s:
            return "f.mins_since_fail"
        w = window_mins
        if w is None:
            m_w = re.search(r"\b(20|25|30|45|60)\s*minutes?\b", s)
            w = int(m_w.group(1)) if m_w else None
        if w == 25:
            return "f.failed_25m"
        if w in (20, 30, 45, 60):
            return f"f.failed_logins_{w}m"
    if ("login" in s or "logged in" in s) and ("minutes" in s or "since" in s):
        return "f.mins_since_login"
    if "different devices" in s or "distinct devices" in s:
        return "f.devices_60m"
    if "different customers" in s or "different people" in s or "distinct customers" in s:
        return "f.dev_people_60m"
    if "big" in s or ("10000" in s and "device" in s):
        return "f.dev_big_60m"

    # Outgoing payment aggregates
    if "outgoing payment" in s or ("transfer" in s and "mfs cash-out" in s and "card payment" in s and "bill payment" in s):
        if "minutes ago" in s or "since" in s:
            return "f.mins_since_out"
        w = window_mins
        if w is None:
            m_w = re.search(r"\b(10|15|20|25|30|60|90)\s*minutes?\b", s)
            w = int(m_w.group(1)) if m_w else None
        if "total" in s or "sum" in s or "amount" in s:
            if w == 30 and ("including this" in s or "plus this" in s or "counts" in s):
                return "f.out_sum_30m_inc"
            if w in (15, 30, 60, 90):
                return f"f.out_sum_{w}m"
        if w == 60:
            return "f.out_cnt_60m"
        if w in (10, 15, 20, 25, 30):
            return f"f.out_count_{w}m"

    if "new payee" in s and ("sum" in s or "total" in s) and "90" in s:
        return "f.out_new_sum_90m"

    # Counterparty / beneficiary built-ins & features
    if "confirmed" in s and "fraud" in s:
        return "counterparty.confirmed_fraud"
    if "never paid before" in s or "payee is new" in s or "new payee" in s:
        return "counterparty.is_new"
    if "first paid" in s and "days" in s:
        return "counterparty.first_seen_days"
    if "first_seen" in s or "first paid" in s:
        return "event.counterparty.first_seen"
    if "added" in s and "beneficiary" in s and "minutes" in s:
        return "counterparty.mins_since_beneficiary_add"
    if ("different" in s or "distinct" in s) and ("sender" in s or "account" in s or "payer" in s) and "payee" in s:
        w = window_mins
        if w is None:
            m_w = re.search(r"\b(15|30|60)\s*minutes?\b", s)
            w = int(m_w.group(1)) if m_w else None
        if w == 15:
            return "f.senders_15m"
        if w == 30:
            return "f.cp_senders_30m"
        if w == 60:
            if "including" in s or "also counts" in s:
                return "f.senders_to_cp_60m"
            return "f.payers_60m"

    # MFS cash-out features
    if ("different" in s or "distinct" in s) and "agent" in s:
        return "f.agents_90m"
    if "largest" in s and ("mfs" in s or "cash-out" in s or "cashout" in s):
        return "f.cash_max_45m"
    if ("mfs" in s or "cash-out" in s or "cashout" in s) and "customer" in s:
        return "f.cash_count_60m"
    if ("mfs" in s or "cash-out" in s or "cashout" in s) and ("account" in s or "10" in s):
        return "f.cashouts_10m"

    # Bill pay features
    if "bill payment" in s and ("20" in s or window_mins == 20):
        return "f.bills_20m"

    # Card features
    if "largest" in s and "card" in s:
        if "120" in s or window_mins == 120:
            return "f.card_max_120m"
        return "f.card_max_30m"
    if ("small" in s or "100" in s) and "card" in s:
        return "f.small_card_10m"
    if "card" in s and ("5" in s or "10" in s or "15" in s or "30" in s):
        w = window_mins
        if w is None:
            m_w = re.search(r"\b(5|10|15|30)\s*minutes?\b", s)
            w = int(m_w.group(1)) if m_w else None
        if w == 5:
            return "f.card_cnt_5m"
        if w == 10:
            return "f.card_count_10m"
        if w == 15:
            return "f.card_txn_15m"
        if w == 30:
            return "f.card_30m"

    # Transfer max & customer 60m sum
    if "largest" in s and "transfer" in s:
        return "f.tr_max_60m"
    if ("total" in s or "sum" in s) and ("transfer" in s and "login" in s):
        return "f.cust_amt_60m"

    # Memo features vs current memo
    if "last" in s and "memo" in s:
        if "cash-out" in s or "outgoing" in s:
            return "f.last_out_memo"
        return "f.last_memo"
    if "memo" in s:
        return "event.memo"

    # Built-in txn & account facts
    if "available balance" in s or ("account" in s and "balance" in s) or "could still spend" in s:
        return "account.balance"
    if "percentage" in s or "percent" in s or "monthly average" in s:
        if "average monthly" in s and ("percent" not in s and "percentage" not in s):
            return "event.customer.avg_monthly_out"
        return "txn.amount_pct_of_monthly_avg"
    if "hour" in s and ("dhaka" in s or "clock" in s or "time" in s or "event" in s):
        return "txn.hour"
    if "usual city" in s or "home city" in s or "home_geo" in s or "home geo" in s:
        if "same as" in s or "matches" in s or "in the customer's" in s or "is home" in s:
            return "txn.geo_is_home"
        return "event.customer.home_geo"

    # Event fields
    if "amount" in s:
        return "event.amount"
    if "rail" in s:
        return "event.rail"
    if "segment" in s:
        return "event.customer.segment"
    if "age band" in s or "age" in s and "account" not in s:
        return "event.customer.age_band"
    if "account" in s and ("opened" in s or "age" in s):
        return "event.customer.account_age_days"
    if "last active" in s or "inactive" in s:
        return "event.customer.last_active_days"
    if "average monthly" in s:
        return "event.customer.avg_monthly_out"
    if "merchant" in s and "country" in s:
        return "event.merchant.country"
    if "merchant" in s and "category" in s:
        return "event.merchant.category"
    if "merchant" in s:
        return "event.merchant.id"
    if "entry mode" in s or "card was used" in s:
        return "event.entry_mode"
    if "biller" in s:
        return "event.biller_category"
    if "source country" in s:
        return "event.source_country"
    if "source" in s:
        return "event.source"
    if "payee" in s and "bank" in s:
        return "event.counterparty.bank"
    if "payee" in s and "name" in s:
        return "event.counterparty.name"
    if "payee" in s and "account" in s:
        return "event.counterparty.account_id"
    if "device" in s:
        return "event.device_id"
    if "city" in s or "district" in s or "location" in s or "geo" in s:
        return "event.geo"
    if "card" in s:
        return "event.card_id"
    if "agent" in s:
        return "event.agent_id"
    if "account" in s:
        return "event.account_id"

    return f"unknown.{re.sub(r'[^a-z0-9]+', '_', s).strip('_')}"


def _parse_leaf(clause: str, quotes: list[str]) -> dict[str, Any]:
    """Parse a single leaf comparison clause into {"fact": ..., "op": ..., "value": ...}."""
    s = clause.strip().rstrip(".")

    # 1. Event type shorthand: "it's a transfer" / "the event is a card payment"
    m_ev = re.fullmatch(
        r"(?:it'?s|it is|this event is|the event is)\s+(.+)",
        s,
        re.IGNORECASE,
    )
    if m_ev:
        rhs = m_ev.group(1).strip()
        for pat, ev_type in _EVENT_TYPE_PHRASES:
            if re.fullmatch(pat, rhs, re.IGNORECASE):
                return {"fact": "event.type", "op": "eq", "value": ev_type}
        if "transfer to a payee" in rhs.lower() and "never paid before" in rhs.lower():
            return {
                "all": [
                    {"fact": "event.type", "op": "eq", "value": "TRANSFER"},
                    {"fact": "counterparty.is_new", "op": "eq", "value": True},
                ]
            }

    # Special phrasing: "a transfer to a payee they have never paid before"
    if re.search(r"transfer\s+to\s+a\s+payee\s+(?:they|this customer)\s+(?:have|has)\s+never\s+paid\s+before", s, re.IGNORECASE):
        return {
            "all": [
                {"fact": "event.type", "op": "eq", "value": "TRANSFER"},
                {"fact": "counterparty.is_new", "op": "eq", "value": True},
            ]
        }

    # Special phrasing: "the customer's SIM was swapped 60 minutes ago or less"
    m_sim = re.search(
        r"sim\s+was\s+swapped\s+(-?\d+)\s+minutes?\s+ago\s+(or\s+less|or\s+more)|"
        r"latest\s+sim\s+swap\s+was\s+(-?\d+)\s+minutes?\s+ago\s+(or\s+less|or\s+more)",
        s,
        re.IGNORECASE,
    )
    if m_sim:
        num = int(m_sim.group(1) or m_sim.group(3))
        dir_str = (m_sim.group(2) or m_sim.group(4)).lower()
        op = "lte" if "less" in dir_str else "gte"
        return {"fact": "f.mins_since_sim_swap", "op": op, "value": num}

    # Special phrasing: "has failed to log in 2 or more times in the 45 minutes before this event"
    m_fail = re.search(
        r"failed\s+to\s+log\s+in\s+(?:(at\s+least|more\s+than|less\s+than|no\s+more\s+than)\s+)?(\d+)(?:\s+(or\s+more|or\s+less))?\s+times?\s+in\s+the\s+(\d+)\s+minutes?",
        s,
        re.IGNORECASE,
    )
    if m_fail:
        prefix, num_s, suffix, win_s = m_fail.groups()
        num, win = int(num_s), int(win_s)
        op = _op_from_bounds(prefix, suffix)
        fact = "f.failed_25m" if win == 25 else f"f.failed_logins_{win}m"
        return {"fact": fact, "op": op, "value": num}

    # Special phrasing: "already sent/made 1 or more / at least 1 outgoing payment(...) in the N minutes before this one"
    m_out = re.search(
        r"(?:already\s+(?:sent|made)|made)\s+(?:(at\s+least|more\s+than|less\s+than|no\s+more\s+than)\s+)?(\d+)(?:\s+(or\s+more|or\s+less))?\s+outgoing\s+payments?.*?in\s+the\s+(\d+)\s+minutes?",
        s,
        re.IGNORECASE,
    )
    if m_out:
        prefix, num_s, suffix, win_s = m_out.groups()
        num, win = int(num_s), int(win_s)
        op = _op_from_bounds(prefix, suffix)
        fact = "f.out_cnt_60m" if win == 60 else f"f.out_count_{win}m"
        return {"fact": fact, "op": op, "value": num}

    # Special phrasing: "the payee is a confirmed fraudster"
    if re.search(r"payee\s+is\s+(?:a\s+)?confirmed\s+fraudster", s, re.IGNORECASE):
        return {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True}

    # Special phrasing: "age band is aged 60 or more" -> eq "60+"
    m_age = re.match(r"(.+?age\s*band)\s+(?:is|equals)\s+(.+)$", s, re.IGNORECASE)
    if m_age:
        return {"fact": "event.customer.age_band", "op": "eq", "value": _restore_value(m_age.group(2), quotes)}

    # 2. General operator patterns
    # is_missing
    m_miss = re.match(r"(.+?)\s+is\s+missing\s+or\s+null$", s, re.IGNORECASE)
    if m_miss:
        return {"fact": _resolve_fact_from_lhs(m_miss.group(1), quotes), "op": "is_missing", "value": None}

    # contains_any
    m_ca = re.match(r"(.+?)\s+contains\s+any\s+of\s+these,\s+ignoring\s+case:\s*(.+)$", s, re.IGNORECASE)
    if m_ca:
        lhs, rhs = m_ca.group(1), m_ca.group(2)
        return {"fact": _resolve_fact_from_lhs(lhs, quotes), "op": "contains_any", "value": _parse_list_items(rhs, quotes)}

    # in / not_in
    m_in = re.match(r"(.+?)\s+is\s+(one|none)\s+of(?:\s+these)?:\s*(.+)$", s, re.IGNORECASE)
    if not m_in:
        m_in = re.match(r"(.+?)\s+is\s+(one|none)\s+of\s+(.+)$", s, re.IGNORECASE)
    if m_in:
        lhs, kind, rhs = m_in.group(1), m_in.group(2).lower(), m_in.group(3)
        op = "in" if kind == "one" else "not_in"
        return {"fact": _resolve_fact_from_lhs(lhs, quotes), "op": op, "value": _parse_list_items(rhs, quotes)}

    # Numeric bounds: "X is at least N", "X is N or more", "X is more than N", etc.
    m_bnd = re.match(
        r"(.+?)\s+(?:is|was|equals)\s+(?:(at\s+least|more\s+than|less\s+than|no\s+more\s+than)\s+)?(-?\d+)(?:\s*(?:taka|minutes?|mins?|days?|hours?|%))?(?:\s+(or\s+more|or\s+less))?$",
        s,
        re.IGNORECASE,
    )
    if m_bnd:
        lhs, prefix, num_s, suffix = m_bnd.groups()
        if prefix or suffix:
            op = _op_from_bounds(prefix, suffix)
            return {"fact": _resolve_fact_from_lhs(lhs, quotes), "op": op, "value": int(num_s)}

    # neq
    m_neq = re.match(r"(.+?)\s+(?:is\s+not\s+equal\s+to|is\s+something\s+other\s+than)\s+(.+)$", s, re.IGNORECASE)
    if m_neq:
        lhs, rhs = m_neq.group(1), m_neq.group(2)
        return {"fact": _resolve_fact_from_lhs(lhs, quotes), "op": "neq", "value": _restore_value(rhs, quotes)}

    # eq
    m_eq = re.match(r"(.+?)\s+(?:is\s+equal\s+to|equals|is|was)\s+(.+)$", s, re.IGNORECASE)
    if m_eq:
        lhs, rhs = m_eq.group(1), m_eq.group(2)
        return {"fact": _resolve_fact_from_lhs(lhs, quotes), "op": "eq", "value": _restore_value(rhs, quotes)}

    # Rail shorthand: "sent by RTGS" / "via NPSB"
    m_rail = re.search(r"\b(?:sent\s+by|via|over)\s+(npsb|beftn|rtgs|internal)\b", s, re.IGNORECASE)
    if m_rail:
        return {"fact": "event.rail", "op": "eq", "value": m_rail.group(1).upper()}

    raise CompilationError(f"Cannot parse leaf condition: {clause}")


def _op_from_bounds(prefix: str | None, suffix: str | None) -> str:
    p = (prefix or "").lower()
    sf = (suffix or "").lower()
    if "at least" in p or "or more" in sf:
        return "gte"
    if "no more than" in p or "or less" in sf:
        return "lte"
    if "more than" in p:
        return "gt"
    if "less than" in p:
        return "lt"
    return "eq"


def _parse_condition(cond_text: str, quotes: list[str]) -> dict[str, Any]:
    """Recursively parse a condition expression into all/any/not/leaf AST."""
    s = cond_text.strip().strip(",")
    if not s:
        return {"all": []}

    # Empty groups
    if re.search(r"all\s+of\s+an\s+empty\s+list\s+of\s+conditions", s, re.IGNORECASE):
        return {"all": []}
    if re.search(r"(?:any|one)\s+of\s+an\s+empty\s+list\s+of\s+conditions", s, re.IGNORECASE):
        return {"any": []}

    # Negation: "it is not the case that ..."
    m_not = re.match(r"^it\s+is\s+not\s+the\s+case\s+that\s+(.+)$", s, re.IGNORECASE)
    if m_not:
        return {"not": _parse_condition(m_not.group(1), quotes)}

    # Explicit colon list: "three things come together: ..." / "all of these: ..." / "any one of these: ..."
    m_colon = re.match(
        r"^(?:(all\s+of\s+these|all\s+of\s+the\s+following|\w+\s+things(?:\s+come\s+together)?)|"
        r"(any\s+(?:one\s+)?of\s+these|any\s+of\s+the\s+following))\s*:\s*(.+)$",
        s,
        re.IGNORECASE,
    )
    if m_colon:
        is_all = m_colon.group(1) is not None
        body = m_colon.group(3)
        sep = r",?\s+and\s+|,\s*" if is_all else r",?\s+or\s+|,\s*"
        items = _split_top_level(body, sep)
        children = [_parse_condition(item, quotes) for item in items]
        return {"all": children} if is_all else {"any": children}

    # "both A and B" / "either A or B"
    _OR_SEP = r",?\s+or\s+(?!(?:less|more|null|older)\b)"
    _AND_SEP = r",?\s+and\s+(?!(?:keep|don't|do\s+not|freeze)\b)"

    m_either = re.match(r"^either\s+(.+)$", s, re.IGNORECASE)
    if m_either:
        parts = _split_top_level(m_either.group(1), _OR_SEP)
        if len(parts) > 1:
            return {"any": [_parse_condition(p, quotes) for p in parts]}

    m_both = re.match(r"^both\s+(.+)$", s, re.IGNORECASE)
    if m_both:
        parts = _split_top_level(m_both.group(1), _AND_SEP)
        if len(parts) > 1:
            return {"all": [_parse_condition(p, quotes) for p in parts]}

    # Top-level AND connectors (including ", and on top of both of those ")
    and_parts = _split_top_level(
        s,
        r",?\s+and\s+on\s+top\s+of\s+(?:both\s+of\s+)?those\s+|" + _AND_SEP,
    )
    if len(and_parts) > 1:
        return {"all": [_parse_condition(p, quotes) for p in and_parts]}

    # Top-level OR connectors (never split "or less", "or more", "or null", "or older")
    or_parts = _split_top_level(s, _OR_SEP)
    if len(or_parts) > 1:
        return {"any": [_parse_condition(p, quotes) for p in or_parts]}

    return _parse_leaf(s, quotes)


def compile_rule(rule: dict[str, Any]) -> dict[str, Any]:
    """Compile a single JSON rule {id, priority, enabled, text} into executable AST."""
    text = rule.get("text")
    if not isinstance(text, str) or not text.strip():
        raise CompilationError("Rule text must be a non-empty string.")

    protected, quotes = _protect_quotes(text)
    cond_text, then_obj, stop_flag = _extract_outcome(protected)
    when_ast = _parse_condition(cond_text, quotes)

    return {
        "id": rule["id"],
        "priority": rule["priority"],
        "enabled": rule["enabled"],
        "when": when_ast,
        "then": then_obj,
        "stop": stop_flag,
    }


def compile_ruleset(ruleset: dict[str, Any]) -> dict[str, Any]:
    """Compile a complete ruleset from SESSION_START or RULES_UPDATE."""
    if not isinstance(ruleset, dict):
        raise CompilationError("Ruleset must be an object.")
    raw_rules = ruleset.get("rules", [])
    compiled_rules = [compile_rule(r) for r in raw_rules]
    return {
        "version": ruleset.get("version", ""),
        "default": ruleset["default"],
        "rules": compiled_rules,
    }
