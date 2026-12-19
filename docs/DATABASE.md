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

## Later-phase tables (planned)

| Phase | Tables |
|---|---|
| 3 | `market_scores` (each of the 7 score parts stored separately, with the exact inputs), `weekly_reports`, `market_regimes`, `economic_events`, `system_alerts` |
| 4 | `research_documents`, `research_chunks` (with pgvector embeddings), `video_sources`, `learning_notes` |
| 5 | `strategy_definitions`, `strategy_versions`, `backtest_runs`, `backtest_trades` |
| 6 | `connected_accounts`, `encrypted_credentials` (encrypted with a key kept outside the database), `account_permissions` |
| 7 | `trade_proposals`, `orders` (with unique idempotency key to block duplicate orders), `fills`, `positions`, `paper_orders`, `portfolio_snapshots`, `risk_limits`, `risk_events`, `trade_journal` (append-only) |
| 8 | `agent_runs` scoring, `strategy_health` |

## Retention

- Audit events, orders, fills and journal: kept forever.
- Raw market candles: 1-minute data kept 90 days; hourly and daily data kept forever.
- AI call logs: 180 days.
- Failed login records: 30 days.
