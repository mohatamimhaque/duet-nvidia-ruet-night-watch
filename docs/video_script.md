# Night Watch — Submission Video Script

**Target Duration:** 3–4 minutes  
**Format:** Screen recording (architecture/code walkthrough + live terminal/API demo)

---

## 0:00 – 0:25 | Intro & Solution Architecture

> **On screen:** Show project root (`README.md`, `app/`, `api/index.py`, `database/migrations/001_initial_schema.sql`).

**Script:**
> "Hi, this is our solution for **Mission 01: Night Watch** at the Byte City AI Hackathon.
>
> We built a real-time fraud rule engine and bank ledger API using **FastAPI** and **Pydantic v2** in Python, deployed as a serverless ASGI app on **Vercel** (`api/index.py`), with all session state persisted in **Supabase PostgreSQL** via `psycopg` connection pooling.
>
> Persisting every night's state in PostgreSQL—using `bytecity_sessions`, `bytecity_accounts`, `bytecity_events`, `bytecity_reservations`, `bytecity_hourly_holds`, `bytecity_confirmed_fraud_payees`, and `bytecity_gap_waits`—means multiple nights can run concurrently across serverless instances with zero shared-memory state."

---

## 0:25 – 0:55 | How `/decide` Processes Events

> **On screen:** Open `app/main.py` and `app/schemas/events.py`.

**Script:**
> "Our service exposes two endpoints in `app/main.py`: `GET /health`, which returns `{"status": "ok"}`, and `POST /decide`, which processes every event synchronously.
>
> First, `validate_event_payload` in `app/schemas/events.py` checks the JSON envelope and event-specific fields, returning exact `400` codes like `MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, or `UNKNOWN_TYPE`—without consuming the event's sequence turn.
>
> Next, `process_event` in `app/engine/event_processor.py` acquires a row-level lock on the session (`SELECT ... FOR UPDATE`), checks `UNKNOWN_SESSION` and `UNKNOWN_ACCOUNT`, and routes the event through ordering, idempotency, and the 7-step decision pipeline."

---

## 0:55 – 1:40 | How the Rule Engine Works

> **On screen:** Open `app/rules/keywords.py`, `app/rules/compiler.py`, `app/rules/evaluator.py`, and `app/engine/feature_engine.py`.

**Script:**
> "Instead of calling an external LLM at runtime—which could risk the 8-second timeout—we built a **deterministic natural-language rule compiler** in `app/rules/compiler.py` paired with a **strict-typed AST evaluator** in `app/rules/evaluator.py`.
>
> On `SESSION_START` and `RULES_UPDATE`, `compile_ruleset` maps spoken English phrases to exact Keyword Table names in `app/rules/keywords.py`, supporting all operators (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains_any` with Unicode NFC case-folding, and `is_missing`), nested `all`/`any`/`not` groups, and outcomes. Uncompilable rulesets return `422 COMPILATION_FAILED` while keeping the session's previous ruleset (or default) active.
>
> For every money-out event reaching step 4, `app/engine/feature_engine.py` computes the needed built-in facts and `f.*` sliding-window features over the night's processed history, and `evaluate_ruleset` runs enabled rules in `(priority, id)` order, returning `decision`, `reason_codes`, `matched_rules`, `actions`, and `facts`."

---

## 1:40 – 2:20 | Balances, `HOLD`, `FREEZE`, and Fraud Verdicts

> **On screen:** Open `app/engine/decision_engine.py`.

**Script:**
> "Inside `execute_event_in_turn`, money events follow the exact 7-step bank pipeline:
> 1. **Money in** (`SALARY_CREDIT`, `REMITTANCE_IN`) always credits immediately, even into a frozen account.
> 2. **Frozen check** declines any money-out event on a frozen account with `ACCOUNT_FROZEN`.
> 3. **Funds check** declines if available balance is below `amount` with `INSUFFICIENT_FUNDS`.
> 4. **Rule engine** evaluates the live compiled ruleset.
> 5. **Hold capacity** checks `bytecity_hourly_holds` by Dhaka hour; if `hold_capacity_per_hour` is exhausted, a `HOLD` becomes `APPROVE` with `HOLD_CAPACITY_EXCEEDED` without consuming capacity.
> 6. **Freeze** sets `actions: [{"type": "FREEZE", "account_id": ...}]` and freezes the account if the final decision is `DECLINE` with a matching freeze rule.
> 7. **Apply & store** updates `available_balance`, creates a reservation in `bytecity_reservations` for `HOLD`s, and credits `INTERNAL` transfer receivers immediately on `APPROVE` (or later on `LEGIT` verdict).
>
> When `ANALYST_VERDICT` arrives, `FRAUD` releases an open `HOLD` back to the sender and marks the `TRANSFER` payee in `bytecity_confirmed_fraud_payees`, while `LEGIT` captures the hold and credits any `INTERNAL` receiver."

---

## 2:20 – 2:55 | Duplicate & Out-of-Order Events

> **On screen:** Open `app/engine/event_processor.py`.

**Script:**
> "To handle messy network delivery, every session tracks `next_seq`:
> - **Duplicates:** If an arriving `seq` is already stored, `_check_idempotency` compares canonical JSON payloads. Identical payloads return the exact original stored response—even if rules changed later—while different payloads return `409 PAYLOAD_MISMATCH`.
> - **Out-of-order & dropped events:** If `seq > next_seq`, the request registers a timer in `bytecity_gap_waits` and waits up to `gap_timeout_ms` (1500 ms) for earlier events to arrive and advance `next_seq`. If a missing event never arrives, the waiting event proceeds after the timeout, and any late copy of the skipped `seq` receives `409 STALE_SEQ`."

---

## 2:55 – 3:45 | Live Deployed API Demonstration

> **On screen:** Terminal running `curl` / `Invoke-RestMethod` against your deployed Vercel URL.

**Script:**
> "Now let's demonstrate the deployed API live."

Run these commands in your terminal (replace `<YOUR_VERCEL_URL>` with your deployed URL):

1. **Health check:**
   ```powershell
   curl.exe -s https://<YOUR_VERCEL_URL>/health
   # Expected: {"status":"ok"}
   ```

2. **Start a session (`SESSION_START`):**
   ```powershell
   curl.exe -s -X POST https://<YOUR_VERCEL_URL>/decide `
     -H "Content-Type: application/json" `
     -d '{"session_id":"DEMO-1","seq":1,"type":"SESSION_START","ts":"2026-12-10T22:30:00+06:00","received_at":"2026-12-10T22:30:00+06:00","config":{"night_start":"2026-12-10T22:30:00+06:00","night_end":"2026-12-11T04:00:00+06:00","hold_capacity_per_hour":5,"gap_timeout_ms":1500,"accounts":[{"account_id":"A-1","customer_id":"C-1","balance":80000}],"rules":{"version":"R-1","default":{"decision":"APPROVE","reason":"NONE"},"rules":[{"id":"R-DEMO","priority":10,"enabled":true,"text":"If the amount is 50000 Taka or more, then decline it as an account takeover, freeze the account, and don\u0027t check any further rules."}]}}}'
   ```

3. **Send a `TRANSFER` that triggers `DECLINE` + `FREEZE`:**
   ```powershell
   curl.exe -s -X POST https://<YOUR_VERCEL_URL>/decide `
     -H "Content-Type: application/json" `
     -d '{"session_id":"DEMO-1","seq":2,"type":"TRANSFER","ts":"2026-12-10T22:35:00+06:00","received_at":"2026-12-10T22:35:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":500,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"},"account_id":"A-1","amount":60000,"rail":"NPSB","device_id":"D-1","geo":"Dhaka","counterparty":{"account_id":"X-1","bank":"EBL","name":"Test","first_seen":null}}'
   ```

4. **Send a follow-up event to show `ACCOUNT_FROZEN` & idempotency:**
   ```powershell
   # Re-sending seq 2 returns the exact same cached DECLINE+FREEZE response (idempotency)
   # Sending seq 3 returns DECLINE with reason_codes: ["ACCOUNT_FROZEN"]
   ```

**Closing:**
> "That's Night Watch—fast, deterministic, serverless-safe, and ready for the 48-hour evaluation window. Thank you!"
