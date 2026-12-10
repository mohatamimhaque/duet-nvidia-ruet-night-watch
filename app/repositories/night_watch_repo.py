"""PostgreSQL repository operations for Night Watch (all tables bytecity_*)."""

from __future__ import annotations

from typing import Any
import psycopg
from psycopg.types.json import Jsonb


def get_session(conn: psycopg.Connection, session_id: str, for_update: bool = False) -> dict[str, Any] | None:
    sql = "SELECT * FROM bytecity_sessions WHERE session_id = %s"
    if for_update:
        sql += " FOR UPDATE"
    with conn.cursor() as cur:
        cur.execute(sql, (session_id,))
        return cur.fetchone()


def create_session(
    conn: psycopg.Connection,
    session_id: str,
    night_start: str,
    night_end: str,
    hold_capacity_per_hour: int,
    gap_timeout_ms: int,
    active_ruleset_version: str,
    active_ruleset_json: dict[str, Any],
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bytecity_sessions (
                session_id, night_start, night_end, hold_capacity_per_hour,
                gap_timeout_ms, next_seq, active_ruleset_version, active_ruleset_json
            ) VALUES (%s, %s, %s, %s, %s, 2, %s, %s)
            """,
            (
                session_id,
                night_start,
                night_end,
                hold_capacity_per_hour,
                gap_timeout_ms,
                active_ruleset_version,
                Jsonb(active_ruleset_json),
            ),
        )


def create_accounts(conn: psycopg.Connection, session_id: str, accounts: list[dict[str, Any]]) -> None:
    if not accounts:
        return
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO bytecity_accounts (
                session_id, account_id, customer_id, opening_balance, available_balance, is_frozen
            ) VALUES (%s, %s, %s, %s, %s, FALSE)
            """,
            [
                (session_id, a["account_id"], a["customer_id"], a["balance"], a["balance"])
                for a in accounts
            ],
        )


def get_account(conn: psycopg.Connection, session_id: str, account_id: str) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM bytecity_accounts WHERE session_id = %s AND account_id = %s FOR UPDATE",
            (session_id, account_id),
        )
        return cur.fetchone()


def account_exists(conn: psycopg.Connection, session_id: str, account_id: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM bytecity_accounts WHERE session_id = %s AND account_id = %s",
            (session_id, account_id),
        )
        return cur.fetchone() is not None


def update_account_balance(
    conn: psycopg.Connection,
    session_id: str,
    account_id: str,
    delta: int,
    freeze: bool = False,
) -> int:
    with conn.cursor() as cur:
        if freeze:
            cur.execute(
                """
                UPDATE bytecity_accounts
                SET available_balance = available_balance + %s, is_frozen = TRUE
                WHERE session_id = %s AND account_id = %s
                RETURNING available_balance
                """,
                (delta, session_id, account_id),
            )
        else:
            cur.execute(
                """
                UPDATE bytecity_accounts
                SET available_balance = available_balance + %s
                WHERE session_id = %s AND account_id = %s
                RETURNING available_balance
                """,
                (delta, session_id, account_id),
            )
        row = cur.fetchone()
        return int(row["available_balance"])


def get_event(conn: psycopg.Connection, session_id: str, seq: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM bytecity_events WHERE session_id = %s AND seq = %s",
            (session_id, seq),
        )
        return cur.fetchone()


def store_event(
    conn: psycopg.Connection,
    session_id: str,
    seq: int,
    event: dict[str, Any],
    response_status: int,
    response_body: dict[str, Any],
) -> None:
    cust = event.get("customer") or {}
    cp = event.get("counterparty") or {}
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bytecity_events (
                session_id, seq, event_type, event_ts, customer_id, account_id,
                card_id, device_id, agent_id, counterparty_account_id, amount,
                payload_json, response_status, response_json
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                session_id,
                seq,
                event["type"],
                event["ts"],
                cust.get("id") if isinstance(cust, dict) else None,
                event.get("account_id"),
                event.get("card_id"),
                event.get("device_id"),
                event.get("agent_id"),
                cp.get("account_id") if isinstance(cp, dict) else None,
                event.get("amount"),
                Jsonb(event),
                response_status,
                Jsonb(response_body),
            ),
        )


def get_session_history(conn: psycopg.Connection, session_id: str) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT payload_json
            FROM bytecity_events
            WHERE session_id = %s AND response_status = 200
            ORDER BY seq ASC
            """,
            (session_id,),
        )
        return [row["payload_json"] for row in cur.fetchall()]


def advance_next_seq(conn: psycopg.Connection, session_id: str, new_next_seq: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH upd AS (
                UPDATE bytecity_sessions SET next_seq = %s WHERE session_id = %s
            )
            DELETE FROM bytecity_gap_waits WHERE session_id = %s AND waiting_for_seq < %s
            """,
            (new_next_seq, session_id, session_id, new_next_seq),
        )


def update_session_ruleset(
    conn: psycopg.Connection,
    session_id: str,
    version: str,
    compiled_ruleset: dict[str, Any],
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE bytecity_sessions
            SET active_ruleset_version = %s, active_ruleset_json = %s
            WHERE session_id = %s
            """,
            (version, Jsonb(compiled_ruleset), session_id),
        )


def get_confirmed_fraud_payees(conn: psycopg.Connection, session_id: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT payee_account_id FROM bytecity_confirmed_fraud_payees WHERE session_id = %s",
            (session_id,),
        )
        return {row["payee_account_id"] for row in cur.fetchall()}


def add_confirmed_fraud_payee(
    conn: psycopg.Connection,
    session_id: str,
    payee_account_id: str,
    confirmed_at_seq: int,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bytecity_confirmed_fraud_payees (session_id, payee_account_id, confirmed_at_seq)
            VALUES (%s, %s, %s)
            ON CONFLICT (session_id, payee_account_id) DO NOTHING
            """,
            (session_id, payee_account_id, confirmed_at_seq),
        )


def get_hourly_hold_count(conn: psycopg.Connection, session_id: str, dhaka_hour: str) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT hold_count FROM bytecity_hourly_holds WHERE session_id = %s AND dhaka_hour = %s",
            (session_id, dhaka_hour),
        )
        row = cur.fetchone()
        return int(row["hold_count"]) if row else 0


def increment_hourly_hold_count(conn: psycopg.Connection, session_id: str, dhaka_hour: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bytecity_hourly_holds (session_id, dhaka_hour, hold_count)
            VALUES (%s, %s, 1)
            ON CONFLICT (session_id, dhaka_hour)
            DO UPDATE SET hold_count = bytecity_hourly_holds.hold_count + 1
            """,
            (session_id, dhaka_hour),
        )


def create_reservation(
    conn: psycopg.Connection,
    session_id: str,
    seq: int,
    account_id: str,
    amount: int,
    is_internal_transfer: bool,
    receiver_account_id: str | None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bytecity_reservations (
                session_id, seq, account_id, amount, is_internal_transfer, receiver_account_id, status
            ) VALUES (%s, %s, %s, %s, %s, %s, 'OPEN')
            """,
            (session_id, seq, account_id, amount, is_internal_transfer, receiver_account_id),
        )


def get_reservation(conn: psycopg.Connection, session_id: str, seq: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM bytecity_reservations WHERE session_id = %s AND seq = %s FOR UPDATE",
            (session_id, seq),
        )
        return cur.fetchone()


def resolve_reservation(
    conn: psycopg.Connection,
    session_id: str,
    seq: int,
    new_status: str,
    resolved_by_seq: int,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE bytecity_reservations
            SET status = %s, resolved_by_seq = %s
            WHERE session_id = %s AND seq = %s
            """,
            (new_status, resolved_by_seq, session_id, seq),
        )


def ensure_gap_wait(conn: psycopg.Connection, session_id: str, waiting_for_seq: int) -> float:
    """Ensure a gap_wait row exists and return elapsed seconds since gap_started_at."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO bytecity_gap_waits (session_id, waiting_for_seq, gap_started_at)
            VALUES (%s, %s, NOW())
            ON CONFLICT (session_id, waiting_for_seq) DO NOTHING
            """,
            (session_id, waiting_for_seq),
        )
        cur.execute(
            """
            SELECT EXTRACT(EPOCH FROM (NOW() - gap_started_at)) AS elapsed_s
            FROM bytecity_gap_waits
            WHERE session_id = %s AND waiting_for_seq = %s
            """,
            (session_id, waiting_for_seq),
        )
        row = cur.fetchone()
        return float(row["elapsed_s"]) if row else 0.0
