"""Exact computation of event.*, built-in facts, and f.* features (Rule Language §1.5-1.6, §2)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.rules.keywords import MONEY_OUT_TYPES

DHAKA_TZ = timezone(timedelta(hours=6))


def parse_ts(ts_str: str) -> datetime:
    """Parse ISO-8601 timestamp YYYY-MM-DDTHH:MM:SS+06:00."""
    return datetime.fromisoformat(ts_str)


def dhaka_hour_key(ts: datetime) -> str:
    """Return YYYY-MM-DDTHH in Dhaka clock for hourly hold capacity."""
    return ts.astimezone(DHAKA_TZ).strftime("%Y-%m-%dT%H")


def _flatten_event(event: dict[str, Any], prefix: str = "event") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in event.items():
        key = f"{prefix}.{k}"
        if isinstance(v, dict):
            out.update(_flatten_event(v, key))
        else:
            out[key] = v
    return out


def _get_key(ev: dict[str, Any], key_name: str) -> Any:
    if key_name == "account_id":
        return ev.get("account_id")
    if key_name == "customer.id":
        cust = ev.get("customer")
        return cust.get("id") if isinstance(cust, dict) else None
    if key_name == "card_id":
        return ev.get("card_id")
    if key_name == "device_id":
        return ev.get("device_id")
    if key_name == "counterparty.account_id":
        cp = ev.get("counterparty")
        return cp.get("account_id") if isinstance(cp, dict) else None
    return None


def _in_window(past_ts: datetime, cur_ts: datetime, minutes: int) -> bool:
    diff = (cur_ts - past_ts).total_seconds()
    return 0 <= diff <= minutes * 60


def _mins_since(past_ts: datetime, cur_ts: datetime) -> int:
    return int((cur_ts - past_ts).total_seconds() // 60)


def build_facts_lookup(
    event: dict[str, Any],
    history: list[dict[str, Any]],
    available_balance: int | None,
    confirmed_fraud_payees: set[str],
    needed_facts: set[str],
) -> dict[str, Any]:
    """Compute event.* fields plus all built-in facts and f.* features needed by live rules."""
    lookup: dict[str, Any] = _flatten_event(event)
    ev_type = event.get("type")
    cur_ts = parse_ts(event["ts"])
    cur_dhaka = cur_ts.astimezone(DHAKA_TZ)
    is_money_out = ev_type in MONEY_OUT_TYPES

    # --- Built-in facts ---
    if is_money_out:
        lookup["account.balance"] = available_balance
        lookup["txn.hour"] = cur_dhaka.hour
        cust = event.get("customer") or {}
        if "geo" in event and event["geo"] is not None and cust.get("home_geo") is not None:
            lookup["txn.geo_is_home"] = event["geo"] == cust.get("home_geo")
        avg_out = cust.get("avg_monthly_out", 0)
        amt = event.get("amount", 0)
        lookup["txn.amount_pct_of_monthly_avg"] = (amt * 100) // max(1, avg_out)

    if ev_type == "TRANSFER":
        cp = event.get("counterparty") or {}
        first_seen = cp.get("first_seen")
        lookup["counterparty.is_new"] = first_seen is None
        if first_seen is not None:
            fs_date = date.fromisoformat(first_seen)
            lookup["counterparty.first_seen_days"] = (cur_dhaka.date() - fs_date).days
        cp_acct = cp.get("account_id")
        lookup["counterparty.confirmed_fraud"] = cp_acct in confirmed_fraud_payees if cp_acct is not None else False

        cust_id = (event.get("customer") or {}).get("id")
        if cust_id is not None and cp_acct is not None and "counterparty.mins_since_beneficiary_add" in needed_facts:
            last_add_ts: datetime | None = None
            for h in reversed(history):
                if h.get("type") == "BENEFICIARY_ADD":
                    h_cust = (h.get("customer") or {}).get("id")
                    h_ben = (h.get("beneficiary") or {}).get("account_id")
                    if h_cust == cust_id and h_ben == cp_acct:
                        last_add_ts = parse_ts(h["ts"])
                        break
            if last_add_ts is not None:
                lookup["counterparty.mins_since_beneficiary_add"] = _mins_since(last_add_ts, cur_ts)

    # --- Features (f.*) ---
    for feat in needed_facts:
        if feat.startswith("f."):
            lookup[feat] = _compute_feature(feat, event, cur_ts, history)

    return lookup


def _compute_feature(
    feat: str,
    cur_ev: dict[str, Any],
    cur_ts: datetime,
    history: list[dict[str, Any]],
) -> Any:
    """Compute a single f.* feature per Rule Language §2."""
    # Helper to iterate matching events
    def iter_matching(
        types: set[str],
        key_name: str,
        window_mins: int | None = None,
        include_current: bool = False,
    ) -> list[dict[str, Any]] | None:
        cur_key = _get_key(cur_ev, key_name)
        if cur_key is None:
            return None
        matched: list[dict[str, Any]] = []
        for h in history:
            if h.get("type") not in types:
                continue
            h_key = _get_key(h, key_name)
            if h_key is None or type(h_key) is not type(cur_key) or h_key != cur_key:
                continue
            if window_mins is not None and not _in_window(parse_ts(h["ts"]), cur_ts, window_mins):
                continue
            matched.append(h)
        if include_current and cur_ev.get("type") in types:
            matched.append(cur_ev)
        return matched

    # 1. Distinct counts
    if feat == "f.agents_90m":
        evs = iter_matching({"MFS_CASHOUT"}, "account_id", 90, include_current=True)
        if evs is None:
            return None
        return len({(type(e["agent_id"]), e["agent_id"]) for e in evs if e.get("agent_id") is not None})

    if feat in ("f.cp_senders_30m", "f.senders_15m", "f.senders_to_cp_60m", "f.payers_60m"):
        win = {"f.cp_senders_30m": 30, "f.senders_15m": 15, "f.senders_to_cp_60m": 60, "f.payers_60m": 60}[feat]
        inc = feat != "f.payers_60m"
        evs = iter_matching({"TRANSFER"}, "counterparty.account_id", win, include_current=inc)
        if evs is None:
            return None
        return len({(type(e["account_id"]), e["account_id"]) for e in evs if e.get("account_id") is not None})

    if feat == "f.dev_people_60m":
        evs = iter_matching({"LOGIN", "TRANSFER"}, "device_id", 60)
        if evs is None:
            return None
        vals = set()
        for e in evs:
            cid = _get_key(e, "customer.id")
            if cid is not None:
                vals.add((type(cid), cid))
        return len(vals)

    if feat == "f.devices_60m":
        evs = iter_matching({"LOGIN"}, "customer.id", 60)
        if evs is None:
            return None
        return len({(type(e["device_id"]), e["device_id"]) for e in evs if e.get("device_id") is not None})

    # 2. Counts
    if feat == "f.bills_20m":
        evs = iter_matching({"BILL_PAY"}, "account_id", 20)
        return len(evs) if evs is not None else None

    if feat in ("f.card_cnt_5m", "f.card_count_10m", "f.card_txn_15m", "f.card_30m"):
        win = {"f.card_cnt_5m": 5, "f.card_count_10m": 10, "f.card_txn_15m": 15, "f.card_30m": 30}[feat]
        evs = iter_matching({"CARD_TXN"}, "card_id", win)
        return len(evs) if evs is not None else None

    if feat == "f.small_card_10m":
        evs = iter_matching({"CARD_TXN"}, "card_id", 10)
        if evs is None:
            return None
        return sum(1 for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool) and e["amount"] <= 100)

    if feat == "f.cash_count_60m":
        evs = iter_matching({"MFS_CASHOUT"}, "customer.id", 60)
        return len(evs) if evs is not None else None

    if feat == "f.cashouts_10m":
        evs = iter_matching({"MFS_CASHOUT"}, "account_id", 10)
        return len(evs) if evs is not None else None

    if feat == "f.dev_big_60m":
        evs = iter_matching({"TRANSFER", "MFS_CASHOUT"}, "device_id", 60)
        if evs is None:
            return None
        return sum(1 for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool) and e["amount"] >= 10000)

    if feat == "f.dev_fail_30m":
        evs = iter_matching({"LOGIN"}, "device_id", 30)
        if evs is None:
            return None
        return sum(1 for e in evs if e.get("success") is False)

    if feat in ("f.failed_25m", "f.failed_logins_20m", "f.failed_logins_30m", "f.failed_logins_45m", "f.failed_logins_60m"):
        win = {"f.failed_25m": 25, "f.failed_logins_20m": 20, "f.failed_logins_30m": 30, "f.failed_logins_45m": 45, "f.failed_logins_60m": 60}[feat]
        evs = iter_matching({"LOGIN"}, "customer.id", win)
        if evs is None:
            return None
        return sum(1 for e in evs if e.get("success") is False)

    if feat in ("f.out_cnt_60m", "f.out_count_10m", "f.out_count_15m", "f.out_count_20m", "f.out_count_25m", "f.out_count_30m"):
        win = {"f.out_cnt_60m": 60, "f.out_count_10m": 10, "f.out_count_15m": 15, "f.out_count_20m": 20, "f.out_count_25m": 25, "f.out_count_30m": 30}[feat]
        evs = iter_matching(MONEY_OUT_TYPES, "account_id", win)
        return len(evs) if evs is not None else None

    # 3. Sums
    if feat == "f.cust_amt_60m":
        evs = iter_matching({"TRANSFER", "LOGIN"}, "customer.id", 60)
        if evs is None:
            return None
        return sum(e["amount"] for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool))

    if feat == "f.out_new_sum_90m":
        evs = iter_matching({"TRANSFER"}, "account_id", 90)
        if evs is None:
            return None
        total = 0
        for e in evs:
            cp = e.get("counterparty") or {}
            if cp.get("first_seen") is None and isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool):
                total += e["amount"]
        return total

    if feat in ("f.out_sum_30m_inc", "f.out_sum_15m", "f.out_sum_30m", "f.out_sum_60m", "f.out_sum_90m"):
        win = {"f.out_sum_30m_inc": 30, "f.out_sum_15m": 15, "f.out_sum_30m": 30, "f.out_sum_60m": 60, "f.out_sum_90m": 90}[feat]
        inc = feat == "f.out_sum_30m_inc"
        evs = iter_matching(MONEY_OUT_TYPES, "account_id", win, include_current=inc)
        if evs is None:
            return None
        return sum(e["amount"] for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool))

    # 4. Max (missing if none)
    if feat in ("f.card_max_120m", "f.card_max_30m"):
        win = 120 if feat == "f.card_max_120m" else 30
        evs = iter_matching({"CARD_TXN"}, "card_id", win, include_current=(feat == "f.card_max_120m"))
        if not evs:
            return None
        amts = [e["amount"] for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool)]
        return max(amts) if amts else None

    if feat == "f.cash_max_45m":
        evs = iter_matching({"MFS_CASHOUT"}, "account_id", 45)
        if not evs:
            return None
        amts = [e["amount"] for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool)]
        return max(amts) if amts else None

    if feat == "f.tr_max_60m":
        evs = iter_matching({"TRANSFER"}, "account_id", 60)
        if not evs:
            return None
        amts = [e["amount"] for e in evs if isinstance(e.get("amount"), int) and not isinstance(e.get("amount"), bool)]
        return max(amts) if amts else None

    # 5. Latest value
    if feat == "f.last_memo":
        evs = iter_matching({"TRANSFER"}, "account_id")
        return evs[-1].get("memo") if evs else None

    if feat == "f.last_out_memo":
        evs = iter_matching({"TRANSFER", "MFS_CASHOUT"}, "account_id")
        return evs[-1].get("memo") if evs else None

    if feat == "f.last_reset_method":
        evs = iter_matching({"PASSWORD_RESET"}, "customer.id")
        return evs[-1].get("method") if evs else None

    if feat == "f.new_device":
        evs = iter_matching({"DEVICE_CHANGE"}, "customer.id")
        return evs[-1].get("new_device_id") if evs else None

    # 6. Minutes since
    if feat == "f.mins_since_device_change":
        evs = iter_matching({"DEVICE_CHANGE"}, "customer.id")
        return _mins_since(parse_ts(evs[-1]["ts"]), cur_ts) if evs else None

    if feat == "f.mins_since_fail":
        evs = iter_matching({"LOGIN"}, "customer.id")
        if evs:
            fails = [e for e in evs if e.get("success") is False]
            return _mins_since(parse_ts(fails[-1]["ts"]), cur_ts) if fails else None
        return None

    if feat == "f.mins_since_login":
        evs = iter_matching({"LOGIN"}, "customer.id")
        if evs:
            ok = [e for e in evs if e.get("success") is True]
            return _mins_since(parse_ts(ok[-1]["ts"]), cur_ts) if ok else None
        return None

    if feat == "f.mins_since_out":
        evs = iter_matching(MONEY_OUT_TYPES, "account_id")
        return _mins_since(parse_ts(evs[-1]["ts"]), cur_ts) if evs else None

    if feat == "f.mins_since_reset":
        evs = iter_matching({"PASSWORD_RESET"}, "customer.id")
        return _mins_since(parse_ts(evs[-1]["ts"]), cur_ts) if evs else None

    if feat == "f.mins_since_sim_swap":
        evs = iter_matching({"SIM_SWAP"}, "customer.id")
        return _mins_since(parse_ts(evs[-1]["ts"]), cur_ts) if evs else None

    return None
