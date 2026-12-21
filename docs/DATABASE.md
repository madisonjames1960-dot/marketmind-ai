# MarketMind AI — Database Design

Database: **PostgreSQL** (on Neon). Changes to tables are tracked with **Alembic migrations** (`backend/alembic/versions/`), so the database can always be rebuilt or upgraded step by step.

Every table that belongs to a user has a `user_id` linked to `users.id`. Deleting a user removes their data with them (`ON DELETE CASCADE`), except the audit log.

## Phase 1 tables (built)

| Table | Holds | Key rules |
|---|---|---|
| `users` | Email, name, scrambled password (Argon2), role | Email is unique (case-insensitive) |
| `user_settings` | Timezone, currency, operating mode, experience level, answer style, risk limits | One row per user. Operating mode can only be `research` until later phases. Risk limits have safe defaults (0.25% per trade, 1% daily, 2% weekly, 5% monthly review, 2 positions, no leverage). |
| `sessions` | Login sessions | Only a **hash** of the session token is stored, so a stolen database cannot be used to log in. Expires after 7 days. Can be revoked. |
| `login_attempts` | Failed/successful logins | Used to lock an email for 15 min after 5 wrong tries |
| `audit_events` | Permanent action log (sign-ups, logins, setting changes, AI calls) | **Cannot be edited or deleted** — a database trigger blocks it |
| `ai_agents` | The 10 specialist agents + coordinator: name, role, phase they go live | Seeded by migration |
| `ai_conversations` | Your chat threads | Belongs to one user |
| `ai_messages` | Every message in a thread, which agent answered | Belongs to one conversation |
| `model_invocations` | Every AI call: provider, model, task, time taken, tokens, errors | For cost and quality tracking. Stores references, not secrets. |

## Phase 2 tables (built)

| Table | Holds |
|---|---|
| `market_cache` | Short-lived copies of prices (2–15 min) and daily history (6 h) so free API limits aren't exceeded. Keeps the source's data time and our fetch time. |
| `research_sources` | Every news/web/social source the tools returned: URL (unique), title, publisher, reliability category, published time, retrieved time, excerpt, related markets. |

The market list itself lives in code (`backend/app/market/universe.py`) so it is versioned with the app. When brokers arrive (Phase 6), a per-account table will record which markets each account can actually trade.

## Phase 3 tables (built)

| Table | Holds |
|---|---|
| `weekly_reports` | Each report (kind: weekly = Sunday, refresh = Monday, daily, manual), target week, timezone used, all 15 sections as JSON, optional AI-written summary and who wrote it. |
| `market_scores` | One row per market per report: total, coverage %, bias, regime, the 7 parts (points, max, reason) and the exact inputs used — so every score can be re-checked. |
| `notifications` | In-app alerts: report ready, new idea, idea invalidated, high-impact event within 24h. |

Economic calendar events are cached in `market_cache` (2 hours) and copied into each report.

## Phase 4 tables (built) — migration `0005`

| Table | Holds |
|---|---|
| `academy_sources` | Each thing added to the Academy: kind (youtube, pdf, text, csv, note), title, YouTube link or file name, size, link to the private original in Vercel Blob, status and progress, the extracted text or transcript (`[MM:SS]` lines / `[Page N]` markers), study notes (JSON) and which model wrote them, and a `meta` JSON (page count, CSV profile, work state, warnings). |
| `academy_chunks` | Small pieces (~1,400 characters) of each source's text, with page or video time. `embedding vector(768)` (pgvector, HNSW index, cosine) for meaning search and `tsv` (generated full-text column, GIN index) for word search. |
| `strategy_specs` | Strategy forms: name, the 10 parts (null = missing), where in the source, unverified claimed results, which parts the user edited, completeness %. Status can only be `research_only` (database check). |

All three belong to a user (`ON DELETE CASCADE`). Deleting a source deletes its chunks and strategies, and the backend deletes its stored original first. The `vector` extension is installed by the migration (`CREATE EXTENSION IF NOT EXISTS vector`).

## Phase 5 tables (built) — migration `0006`

| Table | Holds |
|---|---|
| `price_history` | Past candles saved for testing: symbol, timeframe (`1h`, `4h`, `1day`, or `rate` for conversion prices), time, open, high, low, close, volume. One row per (symbol, timeframe, time); new downloads update old rows. Shared by all users (market data, not personal). |
| `strategy_rules` | Testable rules for a strategy form, in versions: the rules JSON (fixed building blocks), the parts that can't be tested, assumptions, who made them (`ai` or `user`), when the user confirmed them, and a fingerprint of the form so the Lab can tell when the form changed. A test can only use confirmed rules. |
| `backtest_runs` | Every test: market, timeframe or file, dates, settings (start money, risk %, costs, smallest trade, and a full copy of the rules used), status and progress, the results JSON (summary, trades, money line, 4 gates, walk-forward pieces, Monte Carlo, warnings) and the verdict. |

`strategy_rules` and `backtest_runs` belong to a user (`ON DELETE CASCADE`). A run's links to its strategy form and rules are `ON DELETE SET NULL`, so deleting an Academy source keeps its tests (they hold their own copy of the rules). **Tests can't be deleted:** a database trigger (`trg_backtest_runs_no_delete`) blocks deleting a run unless its owner's account is being deleted.

## Phase 6 tables (built) — migration `0007`

| Table | Holds |
|---|---|
| `connected_accounts` | One row per account: provider (`paper`, `binance`, `bybit`, `okx`, `mt5`), name, `demo`/`live`, access mode (`read_only`, `paper`, `demo_trading` on demo only, `live_trading` on real only — database check since `0008`), `live_unlocked_at` (Phase 7), status, masked account number (last 4), currency, permissions the broker reported for the key, capabilities (MT5 server, leverage), last sync time and last error. |
| `encrypted_credentials` | The sealed API key (base64 sealed box — only the Frankfurt gateway can open it), which gateway key sealed it, and the last 4 characters of the API key for display. No plain key or secret is ever stored. |
| `connector_tokens` | MT5 connector codes, stored only as SHA-256 hashes, with last-used and revoked times. |
| `portfolio_snapshots` | What the broker reported at one moment: currency, equity, available, margin used, open P/L, balances, positions, open orders (JSON) and the reconciliation checks. |
| `broker_trades` | Fills/deals copied from the broker, unique per (account, broker trade id): symbol, side, size, price, fee, realised P/L and its currency, time, kind (`trade`, `deposit`, `withdrawal` — deposits/withdrawals are never profit). |

All belong to an account that belongs to a user (`ON DELETE CASCADE`): removing a connection deletes its sealed key, codes, snapshots and copied history.

## Phase 7 tables (built) — migration `0008`

| Table | Holds |
|---|---|
| `trade_proposals` | Every trade idea (from you, the AI or a strategy): account, market, side, price when checked, stop-loss, target, risk %, risk amount, size, source, reason, status (`blocked`, `waiting`, `approved`, `placed`, `failed`, `rejected`, `expired`), the full risk-engine result (JSON), unique idempotency key (no double trades), expiry and who decided (`you`, `autonomous`, `risk_engine`, `expired`, `emergency_stop`). A database check keeps the stop and target on the right sides. |
| `trade_positions` | Each trade MarketMind opened: money (`paper`/`demo`/`real`), provider, market and broker symbol, side, size, entry, stop, target, status (`opening`, `open`, `closing`, `closed`, `failed`), stop confirmed at the broker, exit price, close reason, result after costs, broker references (order ids, MT5 ticket). |
| `trade_orders` | Every instruction sent to an exchange or queued for the MT5 connector, with the answer (`queued`, `picked`, `done`, `failed`, `cancelled`). |
| `trade_journal` | Plain-word line for every idea, check, decision, order, fill, close, mode change, emergency stop and unlock. **Append-only:** a database trigger refuses UPDATE and DELETE (rows go only when the user account is deleted). |
| `strategy_activations` | A Strategy Lab test with verdict Passed switched on for one account: rules copy, market, timeframe, last candle checked, last note. |

New columns: `user_settings.emergency_stop / emergency_reason / emergency_at / live_max_risk_usd (default 2, max 10) / live_daily_loss_usd (default 5, max 25)`; `connected_accounts.live_unlocked_at`.

## Phase 8 tables (built) — migration `0009` (Market Mind)

| Table | Holds |
|---|---|
| `mind_strategies` | The user's own strategies added to the Market Mind library (copied from a confirmed Strategy Lab rule set): key, family, name, version, rules, active flag. The 10 built-in strategies live in code (`app/mind/library.py`). |
| `mind_runs` | Every study: market, timeframe, settings (costs, risk, library snapshot, `method` version), status/progress, results (verdict and checks, adaptive vs rivals, per-piece results, choice per market type, strategy × market-type matrix, regime check), verdict (`proven`, `not_better`, `no_edge`, `too_few_trades`) and `live_allowed`. **Can't be deleted** (trigger `mind_runs_no_delete`); a check allows `live_allowed` only when the verdict is `proven`. |
| `mind_activations` | A market + timeframe + account that Market Mind watches (at most 6 at once), last candle checked, last note. |
| `mind_decisions` | Every decision Market Mind made while watching (idea / no_trade / no_signal / hold / regime change): market type and confidence, the study it used, chosen strategy, summary, link to the idea. **Append-only** (trigger `mind_decisions_no_change`). |

New columns: `user_settings.max_drawdown_pct` (default 5), `max_losing_streak` (3), `losing_streak_pause_hours` (24), `max_open_risk_pct` (0.5); `trade_proposals.mind_activation_id`, and `source` may now be `mind`.

## Later-phase tables (planned)

| Phase | Tables |
|---|---|
| Later | `agent_runs` scoring (AI accuracy) |

## Retention

- Audit events, orders, fills and journal: kept forever.
- Raw market candles: 1-minute data kept 90 days; hourly and daily data kept forever.
- AI call logs: 180 days.
- Failed login records: 30 days.

## Migration `0010` (Tutor agent row)
Adds the `tutor` row to `ai_agents` when it is missing. Older databases were made before the Tutor existed, so saving a Tutor answer failed with a foreign key error. New agents must always come with a migration like this one, because `0001` only seeds the agents that exist when a database is first made.


## Dec 21 tables (migration 0011)

| Table / column | Holds | Key rules |
|---|---|---|
| `users.approved_at`, `approved_by` | When the owner approved the account | NULL = waiting; waiting accounts can't sign in. The migration made the account with the most Market Mind studies (then most activity, then oldest) the owner and set every other existing account to member + waiting. |
| `platform_settings` | One row: sign-ups open, most users, real money for others, signals on, daily limits | Only the owner changes it (Admin page) |
| `push_subscriptions` | Devices that get phone alerts: browser push address and its public keys | Belongs to one user; dead ones are removed |
| `signals` | Every signal: market, side, entry, stop-loss, take-profit, reason, proof, take-by time, result | Shared by all approved users. A trigger blocks deleting, changing prices, or changing a finished signal |
| `signal_responses` | Each user's "took it" / "skipped" and the size shown | One per user per signal |
| `trade_proposals.signal_id` | The signal a chat-prepared trade came from | Approving it counts as "took it" |
| `user_settings.signal_balance`, `signal_alerts` | Balance used for signal sizes, alerts on/off | Each user's own |
