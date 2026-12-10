"""Exact AST evaluator for Night Watch compiled rules (Rule Language §1.2-1.4)."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any

from app.rules.keywords import ALL_KEYWORDS, BUILTIN_FACTS, FEATURES


def _is_int_not_bool(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _strict_equal(a: Any, b: Any) -> bool:
    """Strict JSON type equality: bool is NOT int, strings exact."""
    if type(a) is not type(b):
        return False
    return a == b


def eval_operator(fact_val: Any, op: str, target: Any) -> bool:
    """Evaluate a leaf operator per Rule Language §1.4."""
    if op == "is_missing":
        return fact_val is None

    # Every operator except is_missing is false when fact is missing/null.
    if fact_val is None:
        return False

    if op == "eq":
        return _strict_equal(fact_val, target)

    if op == "neq":
        if type(fact_val) is not type(target):
            return False
        return fact_val != target

    if op in ("gt", "gte", "lt", "lte"):
        if not _is_int_not_bool(fact_val) or not _is_int_not_bool(target):
            return False
        if op == "gt":
            return fact_val > target
        if op == "gte":
            return fact_val >= target
        if op == "lt":
            return fact_val < target
        return fact_val <= target

    if op == "in":
        if not isinstance(target, list):
            return False
        return any(_strict_equal(fact_val, item) for item in target)

    if op == "not_in":
        if not isinstance(target, list):
            return False
        return not any(_strict_equal(fact_val, item) for item in target)

    if op == "contains_any":
        if not isinstance(fact_val, str) or not isinstance(target, list):
            return False
        norm_fact = unicodedata.normalize("NFC", fact_val).lower()
        for item in target:
            if isinstance(item, str):
                norm_item = unicodedata.normalize("NFC", item).lower()
                if norm_item in norm_fact:
                    return True
        return False

    return False


def eval_condition(cond: dict[str, Any], facts_lookup: dict[str, Any]) -> bool:
    """Evaluate a condition tree (all / any / not / leaf)."""
    if "all" in cond:
        return all(eval_condition(child, facts_lookup) for child in cond["all"])
    if "any" in cond:
        return any(eval_condition(child, facts_lookup) for child in cond["any"])
    if "not" in cond:
        return not eval_condition(cond["not"], facts_lookup)

    fact_name = cond.get("fact")
    if fact_name not in ALL_KEYWORDS:
        fact_val = None
    else:
        fact_val = facts_lookup.get(fact_name, None)
    return eval_operator(fact_val, cond.get("op", ""), cond.get("value"))


def collect_referenced_facts(cond: dict[str, Any], out: set[str]) -> None:
    """Collect all keyword names referenced in a condition tree."""
    if "all" in cond:
        for child in cond["all"]:
            collect_referenced_facts(child, out)
    elif "any" in cond:
        for child in cond["any"]:
            collect_referenced_facts(child, out)
    elif "not" in cond:
        collect_referenced_facts(cond["not"], out)
    elif "fact" in cond:
        fact_name = cond["fact"]
        if fact_name in BUILTIN_FACTS or fact_name in FEATURES:
            out.add(fact_name)


@dataclass
class RuleEvalResult:
    decision: str
    reason_codes: list[str]
    matched_rules: list[str]
    should_freeze: bool
    referenced_facts: set[str]


_DECISION_SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def evaluate_ruleset(
    compiled_ruleset: dict[str, Any],
    facts_lookup: dict[str, Any],
) -> RuleEvalResult:
    """Evaluate a compiled ruleset against facts_lookup in priority + id order."""
    rules = [r for r in compiled_ruleset.get("rules", []) if r.get("enabled", True)]
    rules.sort(key=lambda r: (r["priority"], r["id"]))

    referenced_facts: set[str] = set()
    for r in rules:
        collect_referenced_facts(r["when"], referenced_facts)

    matched_rules: list[str] = []
    matched_decisions: list[str] = []
    matched_reasons: list[str] = []
    should_freeze = False

    for r in rules:
        if eval_condition(r["when"], facts_lookup):
            matched_rules.append(r["id"])
            then = r["then"]
            dec = then["decision"]
            matched_decisions.append(dec)
            reason = then["reason"]
            if reason != "NONE" and reason not in matched_reasons:
                matched_reasons.append(reason)
            if dec == "DECLINE" and then.get("freeze", False):
                should_freeze = True
            if r.get("stop", False):
                break

    if not matched_rules:
        default = compiled_ruleset["default"]
        return RuleEvalResult(
            decision=default["decision"],
            reason_codes=[default["reason"]],
            matched_rules=[],
            should_freeze=False,
            referenced_facts=referenced_facts,
        )

    final_decision = max(matched_decisions, key=lambda d: _DECISION_SEVERITY[d])
    if final_decision != "DECLINE":
        should_freeze = False

    reason_codes = matched_reasons if matched_reasons else ["NONE"]
    return RuleEvalResult(
        decision=final_decision,
        reason_codes=reason_codes,
        matched_rules=matched_rules,
        should_freeze=should_freeze,
        referenced_facts=referenced_facts,
    )
