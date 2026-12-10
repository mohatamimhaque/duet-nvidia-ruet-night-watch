-- Migration 001: Initial Night Watch schema
-- Strict rule: Every application table MUST start with bytecity_

CREATE TABLE IF NOT EXISTS bytecity_sessions (
    session_id TEXT PRIMARY KEY,
    night_start TIMESTAMPTZ NOT NULL,
    night_end TIMESTAMPTZ NOT NULL,
    hold_capacity_per_hour INTEGER NOT NULL CHECK (hold_capacity_per_hour >= 0),
    gap_timeout_ms INTEGER NOT NULL CHECK (gap_timeout_ms >= 0),
    next_seq INTEGER NOT NULL DEFAULT 1 CHECK (next_seq >= 1),
    active_ruleset_version TEXT,
    active_ruleset_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bytecity_accounts (
    session_id TEXT NOT NULL REFERENCES bytecity_sessions(session_id) ON DELETE CASCADE,
    account_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    opening_balance BIGINT NOT NULL,
    available_balance BIGINT NOT NULL,
    is_frozen BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (session_id, account_id)
);

CREATE INDEX IF NOT EXISTS idx_bytecity_accounts_cust
    ON bytecity_accounts(session_id, customer_id);

CREATE TABLE IF NOT EXISTS bytecity_events (
    session_id TEXT NOT NULL REFERENCES bytecity_sessions(session_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL CHECK (seq >= 1),
    event_type TEXT NOT NULL,
    event_ts TIMESTAMPTZ NOT NULL,
    customer_id TEXT,
    account_id TEXT,
    card_id TEXT,
    device_id TEXT,
    agent_id TEXT,
    counterparty_account_id TEXT,
    amount BIGINT,
    payload_json JSONB NOT NULL,
    response_status INTEGER NOT NULL,
    response_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (session_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_bytecity_events_acct_ts
    ON bytecity_events(session_id, account_id, event_ts);

CREATE INDEX IF NOT EXISTS idx_bytecity_events_cust_ts
    ON bytecity_events(session_id, customer_id, event_ts);

CREATE INDEX IF NOT EXISTS idx_bytecity_events_card_ts
    ON bytecity_events(session_id, card_id, event_ts);

CREATE INDEX IF NOT EXISTS idx_bytecity_events_dev_ts
    ON bytecity_events(session_id, device_id, event_ts);

CREATE INDEX IF NOT EXISTS idx_bytecity_events_cp_ts
    ON bytecity_events(session_id, counterparty_account_id, event_ts);

CREATE TABLE IF NOT EXISTS bytecity_reservations (
    session_id TEXT NOT NULL REFERENCES bytecity_sessions(session_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    account_id TEXT NOT NULL,
    amount BIGINT NOT NULL CHECK (amount > 0),
    is_internal_transfer BOOLEAN NOT NULL DEFAULT FALSE,
    receiver_account_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'CAPTURED', 'RELEASED')),
    resolved_by_seq INTEGER,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id, account_id) REFERENCES bytecity_accounts(session_id, account_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS bytecity_hourly_holds (
    session_id TEXT NOT NULL REFERENCES bytecity_sessions(session_id) ON DELETE CASCADE,
    dhaka_hour TEXT NOT NULL,
    hold_count INTEGER NOT NULL DEFAULT 0 CHECK (hold_count >= 0),
    PRIMARY KEY (session_id, dhaka_hour)
);

CREATE TABLE IF NOT EXISTS bytecity_confirmed_fraud_payees (
    session_id TEXT NOT NULL REFERENCES bytecity_sessions(session_id) ON DELETE CASCADE,
    payee_account_id TEXT NOT NULL,
    confirmed_at_seq INTEGER NOT NULL,
    PRIMARY KEY (session_id, payee_account_id)
);

CREATE TABLE IF NOT EXISTS bytecity_gap_waits (
    session_id TEXT NOT NULL REFERENCES bytecity_sessions(session_id) ON DELETE CASCADE,
    waiting_for_seq INTEGER NOT NULL,
    gap_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (session_id, waiting_for_seq)
);
