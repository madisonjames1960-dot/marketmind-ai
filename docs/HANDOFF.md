# MarketMind AI — Handoff for the next builder

Read this whole file before touching code. Then read `MarketMind AI spec` (the owner's master spec, summarised below), `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/FEATURE_STATUS.md`.

## The owner
- Ilias (signs in as "Brain"), Lagos, Nigeria (timezone Africa/Lagos). Beginner trader, started coding July 2026.
- Wants **simple, everyday words** in the app and in replies. Brief but complete. One step fully finished before the next.
- Wants production-quality, tested work the first time — not half-built features. Never claim something works without testing it.
- Ask before major architectural changes. Never delete or rebuild existing features without permission. Preserve user data.

## Where everything is
| Thing | Location |
|---|---|
| Code | GitHub `madisonjames1960-dot/marketmind-ai` (private), branch `main` |
| Website | Vercel project `marketmind-ai` (root `frontend/`) → https://marketmind-ai-weld.vercel.app |
| Backend | Vercel project `marketmind-api` (root `backend/`, framework FastAPI, Python 3.12, function timeout 300s) → https://marketmind-api-woad.vercel.app |
| Vercel team | `madisonjames1960-4244` (id `team_NCuFWAxA2IbLEsAyYN2B9MmG`) |
| Database | Neon Postgres "neon-blue-grass", connected to `marketmind-api` via Vercel Storage (env `DATABASE_URL`). pgvector installed by migration 0005. |
| File store | Private Vercel Blob store `marketmind-academy` (id `store_Dl2VOFlbDqO8z4rN`, iad1), connected to `marketmind-api` only → env `BLOB_READ_WRITE_TOKEN`. The website does NOT need it. |
| Backend env (names only) | ENVIRONMENT=production, COOKIE_SECURE=true, AUTO_MIGRATE=true, CORS_ORIGINS, AI_PROVIDER=auto, GEMINI_API_KEY, TWELVEDATA_API_KEY, FINNHUB_API_KEY, TAVILY_API_KEY, CRON_SECRET, BLOB_READ_WRITE_TOKEN, DATABASE_URL (+ Neon's PG* vars). Note: GEMINI_API_KEY and CRON_SECRET are Production only; preview deployments share the production database. |
| Website env | BACKEND_URL=https://marketmind-api-woad.vercel.app |
| Broker gateway | Vercel project `marketmind-gateway` (id `prj_81O4gRp97oWawhwzIzA1TpvgcRL0`, root `gateway/`, FastAPI, region **fra1**, Vercel login wall off — it checks its own signatures) → https://marketmind-gateway.vercel.app. Env: `GATEWAY_PRIVATE_KEY`, `GATEWAY_SECRET` (Sensitive, Production). Set 20 Dec 09:35 UTC. Public `/health` shows `ok`, region and `key_id`. |
| Backend env for the gateway | `GATEWAY_URL=https://marketmind-gateway.vercel.app`, `GATEWAY_SECRET` (same value as the gateway), `GATEWAY_PUBLIC_KEY` (not secret; its `key_id` is `c2a9e322`). Set 20 Dec 09:35 UTC. |
| Leftover | Vercel project `marketmind-region-test` (prj_IpBGUiM2t7fiqV4Sjsl6OwM4DGH6) was only for the region test — can be deleted with the owner's OK. |

The Vercel projects are **not** auto-deploying from Git. Deploy with the Vercel tool `create_deployment` using
`gitSource: {type: "github", org: "madisonjames1960-dot", repo: "marketmind-ai", ref: "main"}`, `target: "production"`, `forceNew: "1"`,
once for `marketmind-api`, once for `marketmind-ai` and (when `gateway/` changed) once for `marketmind-gateway`. Database migrations run automatically on the first request after a deploy (advisory-locked).

## How it is built
- **frontend/**: Next.js 16 + React 19 + Tailwind 4 + TypeScript 5 + lucide icons + Geist font. Dark charcoal/navy, controlled purple accent (`--color-accent #8b7cf6`). The website proxies `/api/*` to the backend (`next.config.ts` rewrites) so the login cookie stays first-party. All API calls go through `src/lib/api.ts` (sends `x-mm-client: web`, needed for CSRF protection).
- **backend/**: FastAPI + SQLAlchemy 2 + Alembic + psycopg 3. Modular monolith: `auth`, `settings_api`, `ai` (orchestrator, providers, tools), `market` (universe, sources, analytics, service), `research` (news/web/social sources), `intelligence` (calendar, sentiment, scoring, report, jobs), `academy` (gemini, blob, extract, analyse, pipeline, search, router), `brokers` (vault, gateway client, service, portfolio, router), `dashboard`.
- **gateway/**: separate tiny FastAPI app (`mmgw/`) for Binance/Bybit/OKX, deployed in Frankfurt. No database. **connector/**: the MT5 Windows connector (zipped into `frontend/public/downloads/`; re-zip when it changes).
- `strategy` module (Phase 5) — see the Phase 5 section below.
- `backend/vercel.json` sets `maxDuration: 300` for `index.py` in code (added 19 Dec after a 60-second timeout) and holds the two crons.
- Migrations: `backend/alembic/versions/0001…0007`. Always add a new numbered migration; test `upgrade` → `downgrade -1` → `upgrade`.
- Sessions: random token in httpOnly cookie, only its SHA-256 stored. Passwords Argon2. 5 wrong logins → 15 min lock. `audit_events` is append-only (DB trigger).
- AI: provider switchboard (Gemini via OpenAI-compatible endpoint with model fallback; Anthropic; OpenAI). Tool loop up to 6 rounds. 24 tools. Each reply stores which tools ran. Setup mode when no key.

## The three rules the owner set — never break them
1. **Market intelligence is independent of trading.** Research/scoring covers the whole universe (`backend/app/market/universe.py`, 53 markets) via market-data sources, never via broker accounts. `market/` and `research/` code must never import broker/execution/order code (a test enforces this).
2. **The AI chat must use real tools**, not just talk. Numbers come from tools/Python. Tools say "not available" instead of guessing.
3. **Trading must stay safe if the AI crashes.** Risk engine = plain deterministic Python, separate worker, no AI. Every live order carries a broker-side stop-loss (bracket/OCO); verify it exists after fill; watchdog pauses autonomous trading if the risk worker stops. A chat message can never authorise a live trade. Live trading off by default.

## Phases
| Phase | Status |
|---|---|
| 1 Foundation (auth, dashboard, AI chat + tools, settings, logs) | ✅ live |
| 2 Market research (universe, Coinbase/Twelve Data/Finnhub/DexScreener/GoPlus, news, web search, reliability labels, Intelligence page) | ✅ live |
| 3 Weekly intelligence (7-part 100-pt score, regimes, calendar, 15-section report, Vercel cron, alerts, Outlook page) | ✅ live (see FEATURE_STATUS for what still needs a live check) |
| 4 Research Academy | ✅ live (see FEATURE_STATUS for what still needs a live check) |
| 5 Strategy Lab (backtests with costs, unseen data, walk-forward, Monte Carlo) | ✅ live (see FEATURE_STATUS for what still needs a live check) |
| 6 Broker connections (MT5 PC connector; Binance, Bybit, OKX via Frankfurt gateway; paper account; read-only) | ✅ live and live-checked 20 Dec (gateway switched on; the owner's own MT5/exchange accounts not added yet) |
| 7 Trading + risk engine + emergency stop + journal (paper, demo, locked real money) | ✅ live and live-checked 20 Dec with pretend money (demo/real orders not yet run against a real broker) |
| 8 Market Mind — adaptive multi-strategy engine (library, market types, evidence choice, NO TRADE, walk-forward vs rivals, health, 3 extra risk limits) | ✅ live and live-checked 20 Dec (no market proven yet) |
| Dec 21: approved users, Admin, daily limits, signals, phone alerts, chat "trade today" | ✅ live 21 Dec (owner said "Put MarketMind live"); live-checked signed in: Admin, Signals (desktop + phone), chat NO TRADE. Not yet seen live: Approve/Reject card (needs a signal), alert on a real phone |
| Later: AI accuracy tracking | not started |

## Phase 4 — MarketMind Academy (built 19–20 Dec)
- Sources: YouTube link (oEmbed check → Gemini reads the public video through its official YouTube-link input, `videoMetadata` 20-minute pieces, `MEDIA_RESOLUTION_LOW`; can't read → user pastes transcript), PDF/TXT/MD/CSV upload, pasted text. No caption scraping, no YouTube Data API key.
- Pipeline (`app/academy/pipeline.py`): `queued → reading → analysing → indexing → ready` (or `needs_transcript` / `failed`). The page drives it with `POST /api/academy/sources/{id}/process`; each call does ONE slow thing (≤95 s AI call) because the website proxy allows 120 s. 429 from Gemini → `wait_seconds: 60`, up to 6 waits.
- Notes + strategy forms by Gemini (JSON), cleaned by code (`analyse.py`). 10 spec parts; null = missing; completeness and the 7 gates are code. `strategy_specs.status` can only be `research_only` (DB check). The user can edit parts (`PATCH /api/academy/strategies/{id}`).
- Search (`search.py`): pgvector cosine (Gemini `gemini-embedding-001`, 768 dims) + Postgres full text, merged by reciprocal rank. Word search alone if Gemini is down.
- Files: ≤ 4 MB → `POST /api/academy/upload?filename=` (raw body), backend saves the original to Blob. > 4 MB → browser `@vercel/blob/client upload()` with `handleUploadUrl: /api/academy/client-token`; the backend signs a 10-minute client token for `academy/<user id>/` only (same format as @vercel/blob), then `POST /api/academy/sources/file` checks the URL is in our store + the user's folder before reading it.
- AI tools: `search_knowledge_base`, `list_academy_sources`, `get_strategy_spec` (all `untrusted_output`). System prompt says to cite title + page/time and never claim the model "learned".
- AI chat (Phase 1 code, small change in Phase 4): on the last tool round it is told to answer from what it has (no more tools), and a busy reply from the AI service (429/5xx) is retried twice (2 s, 5 s); Gemini then moves to the next model in its list.
- Tests: `backend/tests/test_phase4.py` (30 tests) with a fake Gemini/oEmbed/Blob (`httpx.MockTransport`) and a hand-built PDF.

## Phase 5 — Strategy Lab (built 20 Dec)
- Code in `backend/app/strategy/`, website pages `frontend/src/app/app/strategy/` (list, `[id]` strategy, `runs/[id]` results), parts in `src/components/lab/`, types in `src/lib/lab.ts`. API prefix `/api/lab`. Migration `0006` (`price_history`, `strategy_rules`, `backtest_runs` + no-delete trigger).
- **Rules** = fixed building blocks (`rules.py`: indicators SMA/EMA/RSI/ATR/MACD/Bollinger/highest/lowest/stochastic/ADX, price, hour, weekday; compare and cross; stop/target/trail/time exit; long/short/both; timeframes 1h/4h/1day). Gemini only suggests JSON (`translate.py`, 30 a day per user, logged in `model_invocations` as `lab_translate`); `validate()` rejects anything else; the user confirms. User-written rules are confirmed when saved. Rules carry a fingerprint of the form; when the form changes, the rules and old tests show "out of date".
- **Data** (`data.py`): Twelve Data `time_series` (5,000 candles, UTC, 1 credit via `service.take_twelve_credits`), Coinbase candles paged backwards (1h up to 10,000, daily 3,000), 4h built from 1h. Saved in `price_history`, fresh for 20 hours (`market_cache` kind `lab_history`). Unfinished candles are dropped on download and on load. Crosses like EUR/GBP also download a daily conversion price (previous day's close is used). CSV files come from the Academy's stored original (`parse_csv`: MT5, ISO, unix).
- **Engine** (`engine.py`): signal on close, enter next open, stop before target on the same candle, gaps exit at the open; costs = spread + fee (round trip) + slippage each side + optional overnight; size from risk % and stop distance; smaller than the broker minimum (`costs.min_size`) → skipped and counted; no leverage (`max_leverage 1.0`).
- **Checks** (`gates`): backtest (≥ 30 trades, profit > 0, profit factor ≥ 1.2); costs (profitable at normal costs, and costs not lowered; 2× costs shown); unseen data (last 30%, ≥ 10 trades and profit); walk-forward (8 blocks, last 6 tested, 9 nearby settings ±25% picked on earlier data, training trades must finish before each piece starts; pass = combined profit and ≥ 4 of 6 profitable). Monte Carlo (1,000 seeded reshuffles) is a warning only. Verdicts: `passed`, `mixed`, `failed`, `too_few_trades`. Results fill gates 2–5 in `academy/analyse.gates` (phase-7 gates show "not available"); `can_trade` stays false.
- Tests run step by step while the results page is open (`POST /api/lab/runs/{id}/process`, lease in `meta.lease_until`), at most 3 running per user. Risk % can't be above the user's own risk limit in Settings.
- AI tools: `list_backtests`, `get_backtest_result` (`untrusted_output`).
- Tests: `backend/tests/test_phase5.py` (28 tests) with fake Twelve Data/Coinbase/Gemini.

## Phase 6 — Broker connections (built 20 Dec)
- Owner's accounts: MT5 (forex broker), Binance, Bybit/OKX, a paper account; both demo and real. He chose the Frankfurt gateway for crypto and the free PC connector for MT5.
- Why the gateway: from Vercel `iad1` Binance answers 451 and Bybit 403; from `fra1` all three answer (tested 20 Dec).
- Keys: `app/brokers/vault.py` seals with `GATEWAY_PUBLIC_KEY` (PyNaCl sealed box). Only the gateway has the private key. The backend signs each gateway call (HMAC of `timestamp.body`, 60 s window). The gateway has GET calls only, no DB, logs no keys.
- **Exchanges are switched on (20 Dec 09:35 UTC):** X25519 key pair + signing secret set on `marketmind-gateway` (`GATEWAY_PRIVATE_KEY`, `GATEWAY_SECRET`) and `marketmind-api` (`GATEWAY_URL`, `GATEWAY_SECRET`, `GATEWAY_PUBLIC_KEY`), both redeployed. Live check 20 Dec 10:05 UTC, signed in: `/api/connections/gateway-check` → `ok: true`, region `fra1`, `keys_match: true`, Binance/Bybit/OKX all reached and answered "key not valid" for the fake key. If the key pair is ever replaced, every saved exchange key must be entered again (old sealed keys can't be opened).
- **Live-checked 20 Dec (signed in as the owner):** paper account created ($10,000, shown on Connections, Portfolio and Overview), Binance setup steps open correctly, Portfolio and Connections pages fine at desktop and phone width, AI Analyst answered "what is in my portfolio" with the real `get_portfolio` tool, MT5 connector zip downloads. No server errors on `marketmind-api` or `marketmind-gateway` since the deploy.
- **Still needs the owner:** run the MT5 connector on his Windows PC; make read-only API keys (no withdrawal) on Binance, Bybit/OKX and add them. Real-account syncs have not been seen live yet.
- Overview "Recent activity" labels for Phase 4–6 events added 20 Dec (`ACTIONS` + `actionLabel()` fallback in `frontend/src/app/app/page.tsx`); new event names still read as words until labelled.
- Withdraw permission → refused before reading; if switched on later, the next sync deletes the sealed key. Trade permission → kept read-only with a warning.
- MT5: `/api/connector/mt5/push` (no cookie, no CSRF header — exempt in `main.py`; Bearer `mmc_…` code, SHA-256 stored; ≥ 20 s between pushes; demo/real must match). Connector pushes every 60 s; data is "old" after 10 min.
- Crypto syncs happen on "Sync now" / "Refresh exchanges" / AI `sync_my_accounts` (≥ 60 s apart); "old" after 30 min. No background sync (Hobby cron is daily).
- Tables (migration 0007): `connected_accounts`, `encrypted_credentials`, `connector_tokens`, `portfolio_snapshots`, `broker_trades`. Since `0008` `access_mode` also allows `demo_trading` (demo only) and `live_trading` (real only).
- Tests: `backend/tests/test_phase6.py` (19, runs the real gateway code in-process with fake exchange readers) and `gateway/tests/test_gateway.py` (10, fake exchange HTTP, asserts GET-only).
- Gotcha: `alembic revision --autogenerate` wrongly wants to drop `academy_chunks.embedding`/`tsv` (pgvector/computed columns). Delete those lines from any new autogenerated migration.

## Phase 7 — Trading, risk engine, emergency stop, journal (built 20 Dec)
- Owner said "Build it all" (20 Dec): paper, approvals, strategy ideas, emergency stop, watcher on his PC, journal, demo orders and real money locked per account behind a checklist. No new cost.
- Code: `backend/app/trading/` (`risk.py` pure checks, `service.py`, `markets.py`, `prices.py`, `journal.py`, `signals.py`, `tick.py`, `router.py`), migration `0008` (`trade_proposals`, `trade_positions`, `trade_orders`, `trade_journal` + no-change trigger, `strategy_activations`; new settings/account columns). Pages `/app/trading`, `/app/risk`, `/app/journal` (`src/lib/trading.ts`, `src/components/trading/parts.tsx`). See ARCHITECTURE §11.
- Endpoints (`/api/trading/...`): `overview`, `check` (dry run), `proposals` (`place=true` = approve in the same tap), `proposals/{id}/approve|reject`, `positions/{id}/close`, `emergency`, `accounts/{id}/trading` (demo switch), `accounts/{id}/live-checklist`, `accounts/{id}/unlock`, `caps`, `journal`, `strategies` (GET/POST/DELETE), `refresh` (30 s throttle). Public `GET /api/cron/trading-tick` (no secret, advisory lock, ≥ 50 s apart). Connector: `GET /api/connector/mt5/orders`, `POST /api/connector/mt5/orders/{id}/result` (Bearer code).
- Gateway `POST /v1/trade` (`gateway/mmgw/trade.py`, `brokers/*_trade.py`): `open_protected` / `close` / `status`, USDT spot, buy-only, cap `GATEWAY_MAX_ORDER_USDT` (default 1000). Unknown result → never retried, marked failed with an alert to check the exchange.
- Connector v2.0.0 (`connector/marketmind_mt5_connector.py`, zip rebuilt): asks "Allow trading?" once (`allow_trading` in its config), magic 707007, refuses if the price moved > 0.3%, lots rounded down from risk, only touches its own positions.
- Real money: checklist in `service.live_checklist`; caps $2/$5 default (max $10/$25); unlock needs password + "I understand this uses real money". Nothing is unlocked.
- **Live-checked 20 Dec (owner's account, pretend money only):** tick endpoint ran (migration applied), Trading/Risk/Journal pages fine on desktop and phone (500 px), bad stop and low reward blocked, Bitcoin paper trade opened and closed (−$73.28 pretend), journal shows every step, emergency stop on/off, mode put back to Research Only. Fixed: menu mode badge now updates at once (`mm:mode-changed` window event).
- **Still needs the owner:** install connector v2 and answer "Allow trading", switch on Algo Trading in MT5; make DEMO exchange keys with spot trading (never withdrawals) and switch on demo trading in the Risk Centre; place the first demo trade himself; optional cron-job.org job (steps in the Risk Centre). Bybit `tpslOrder`, OKX conditional and Binance `STOP_LOSS` stop orders are unverified against the real exchanges. Binance demo uses the first demo host only.
- Tests: `test_phase7_risk.py` (21), `test_phase7.py` (25), `test_phase7_connector.py` (6), `gateway/tests/test_trade.py` (16).

## Phase 8 — Market Mind (built 20 Dec)
- Owner asked for an "Adaptive Multi-Strategy Learning Engine" (20 Dec) and said "Start building". Built inside MarketMind only; **Forex AI was not touched**.
- Code: `backend/app/mind/` (`library.py`, `regime.py`, `choose.py`, `evidence.py`, `runner.py`, `live.py`, `health.py`, `router.py`), migration `0009` (tables `mind_strategies`, `mind_runs` (no delete), `mind_activations`, `mind_decisions` (append-only); 4 new `user_settings` limits; `trade_proposals.mind_activation_id`, source `mind`). Risk additions in `app/trading/risk.py` + `PATCH /api/trading/protections`. Page `/app/mind` (`src/lib/mind.ts`), Risk Centre "Extra safety limits". See ARCHITECTURE §12.
- Endpoints (`/api/mind/...`): `status`, `runs` (POST starts; 20 h gap unless `runner.METHOD_VERSION` changed), `runs/{id}/process` (the open page drives the study, like the Lab), `runs`, `runs/{id}`, `now`, `library` (POST/DELETE), `activations` (POST/DELETE), `decisions`, `health`. The trading tick scans switched-on Market Mind markets.
- `data.load` and live Twelve Data candles drop weekend-break candles for non-crypto markets (`data.drop_weekend`). Old studies made before this were redone on 20 Dec (method 2).
- **Live-checked 20 Dec:** 12 studies, none proven (see FEATURE_STATUS). Nothing switched on in Watch & log. Fixed during the check: stale "no study yet" decision after a study, weekend candles, few-trade strategies scoring high, wording.
- **Still needs the owner:** decide whether to study more markets/timeframes, and whether Forex AI should get the same engine later (ask first).
- Tests: `test_mind.py` (39).

## AI Analyst speed + Tutor (20 Dec, after Phase 8)
- Owner said the Analyst took "forever" and asked to ask it anything, tutored simply. Live logs showed ~70 s answers: the configured Gemini model returned 404 (retired), the next one was busy (503) and was retried 3 times with waits, and long "thinking" made each call ~20 s. A busy answer on the second tool round restarted the whole answer on another model. The Market Mind tool was not the cause.
- Fix in `app/ai/providers.py`: `GeminiProvider._complete` sends each call to the first healthy model; 404 → remembered as retired for 6 h, 429/5xx/timeout → busy for 90 s, and the same call moves to the next model with no wait (tool rounds kept). If every model is busy it waits 2 s once. Thinking: `reasoning_effort` tries `"minimal"`, then `"low"`, then none, per model, and remembers what each model accepts (gemini-3.8-flash refuses "minimal"). 35 s without any reply counts as busy. Each call logs one `ai call` line (model, status, ms, tokens). `reset_model_health()` runs in tests (conftest).
- Tutor: new agent `tutor` (routing words like "how do i", "what is a", "explain", "beginner"); system prompt has a TEACHING section and an APP GUIDE (where things are, how to place a trade). Analyst page says "Ask anything".
- Streaming (live text): `POST /api/ai/chat/stream` returns one JSON object per line: `agent`, `tool`, `text` (a piece of the answer), `ping` every 10 s, then `done` (the saved message, same as `/api/ai/chat`) or `error`. The answer runs in a thread with its own DB session. The Analyst page uses it and shows words as they come; `/api/ai/chat` is kept. Measured 20 Dec: Gemini flash writes ~25–30 words/s, so a full lesson still takes ~20 s, but the first words show in a few seconds.
- Models: the server asks Google once per warm instance which models the key offers (logged as `gemini models`), skips listed fallbacks that aren't offered and adds newer numbered flash models. Fallback order: 2.5-flash (404 on 20 Dec), 3.8, 3.7, 3.6, 3.5 flash, then 3.5-flash-lite. A streamed answer that hasn't started in 25 s counts as busy. Every chat tries gemini-3.5-flash-lite first (`fast_first`; ~4 s on 20 Dec vs 11-35 s to start on the flash models); the bigger flash models are the backup. A 400 with every thinking setting moves to the next model. Streamed tool calls keep Google's extra fields (Gemini 3 needs its thought signature back). Free tier gives 429 "too many requests" quickly; that also moves to the next model.
- Migration `0010` adds the `tutor` row to `ai_agents` (the first live try failed with a foreign key error because 0001 only seeds agents when a database is first made). New agents need a migration like it.
- Deleting chats: "Delete chat" button in the Analyst header for the open chat (icon only on phones), and the trash icons in the conversations list are fully visible on phones (asks to confirm first). Uses the existing `DELETE /api/ai/conversations/{id}`.
- Chat text: numbered steps keep their numbers, indented points stay inside their step, `---` shows as a line, `>` lines read normally.
- Possible next step only if still slow: set `GEMINI_MODEL` on marketmind-api to a model that currently answers (the default `gemini-2.5-flash` returned 404 on 20 Dec; it is now skipped automatically after the first try on each warm server).

## Dec 21 — Approved users, signals, phone alerts, "I want to trade today"
- Owner asked (21 Dec): let other people sign up like Forex AI with him approving each, give accurate signals people place by hand, and let him tell the chat "I want to trade today" so it gets a trade ready that he approves or rejects. Forex AI was not touched.
- Code: `app/auth/router.py` (first account = owner; later ones wait), `app/auth/deps.py` (`require_owner`; waiting accounts refused), `app/admin/router.py` (`/api/admin/users`, `/approve`, `/active`, `/platform`), `app/admin/me.py` (`/api/me/limits`, `/api/me/push*`), `app/core/platform.py` (settings row, daily limits), `app/core/notify.py` (bell + Web Push), `app/core/vapid.py` (key maker), `app/signals/` (`engine.py`, `sizing.py`, `router.py` at `/api/signals`), AI tool `find_trade_now`, `GET /api/trading/proposals/{id}`. Migration `0011`.
- Signals use only the OWNER's newest Market Mind study per market/timeframe; no price data is spent on markets without a proven study. The public trading tick (`/api/cron/trading-tick`) runs them; opening the Signals page asks for a check at most every 2 minutes. A cron-job.org job every 15 minutes keeps them on time.
- Tick: only approved, active accounts get new strategy / Market Mind ideas; open trades are still looked after.
- Website: `/app/signals`, `/app/admin` (owner only in the menu), `IdeaCard` under chat answers, waiting screen after sign-up, owner-only "Update now" on the Outlook, "Today's allowance" in Settings for members, `public/sw.js` + `manifest.webmanifest`.
- Env on `marketmind-api` (Production, set 21 Dec 10:30 UTC): `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` (Sensitive; made with `python -m app.core.vapid`). `VAPID_SUBJECT` defaults to the website address. Replacing the pair means every device must turn alerts on again.
- Migration 0011 ran live 21 Dec: the owner's account (madisonjames1960 Gmail) is the only account and is the owner.
- Tests: `test_users.py` (10), `test_signals.py` (8). 297 backend tests pass.

## Known limits and gotchas
- Academy work only moves forward while an Academy page is open (no background worker on Vercel Hobby). It resumes when the page is opened again.
- Gemini free tier: YouTube reading is a preview feature (8 h of video/day). Very long videos are read 20 minutes per step, up to 3 hours. Scanned PDFs over 14 MB can't be read by the AI (inline limit). Function responses are limited to ~4.5 MB, so originals can't be downloaded back through the API (they are only kept).
- Vercel Blob Hobby: 1 GB storage, 2,000 uploads a month; if passed, Blob stops for 30 days (no charge).
- Twelve Data free plan: 8 credits/minute, 800/day. A shared per-minute counter in `market_cache` (kind `budget`) prevents going over. Spot silver (XAG/USD) is paid-only, so silver uses the SLV fund.
- Fundamental & macro score part is **not measured** (no macro source). Adding FRED (free key) would let it be measured — ask the owner first.
- Reddit not connected (optional free app keys). X is paid — not connected.
- Vercel Hobby cron runs at most once per day per job; two jobs at 06:00 and 06:20 UTC (07:00 and 07:20 Lagos) — after New York midnight, when the calendar feed switches weeks (`backend/vercel.json`). Hobby crons can fire any time within their hour, so both jobs may start together; `jobs.run` builds at most one scheduled report per 6 hours (fixed 20 Dec after the first Sunday report was built twice).
- **Backtests can't be deleted** (database trigger) — by design, so results can't be hidden. Only deleting the user account removes them.
- The owner's Academy has an example note "Example: moving average cross (Strategy Lab check)" and one EUR/USD daily test from the Dec 20 live check (verdict Failed). He can delete the note; its test stays.
- Retrying an Academy source rebuilds its strategy forms, so Lab rules for those forms are lost (tests are kept and still show their own copy of the rules).
- Gemini sometimes answers 503 "busy" or is slow: `academy/gemini.py` moves to the next model on busy/not found, and the Academy pipeline waits and retries on busy/timeout.
- Twelve Data free plan gives at most 5,000 candles per download: about 19 years of daily, 3 years of 4-hour, 10 months of hourly forex.
- Render/Supabase free slots are used by other projects — don't create databases there.
- The owner's other projects (Forex AI, Workflux, etc.) must never be touched.

## How to work
1. `cd backend && pip install -r requirements-dev.txt` · start Postgres 16 **with pgvector** (`apt install postgresql-16-pgvector`) · create `marketmind` + `marketmind_test` DBs (user `marketmind`, password `devpass`, superuser locally so it can create the extension) · `alembic upgrade head` · `pytest` (297 tests must pass) · `cd gateway && pip install pynacl && pytest tests` (26).
2. `cd frontend && npm install && npx tsc --noEmit && npx next build`.
3. Build in small tested steps. Add tests for every feature (backend tests mock all outside services with `httpx.MockTransport`).
4. Check pages in a real browser on desktop and phone width. The build workspace has no local browser (Playwright downloads are blocked), so signed-in pages are checked on the live site in the cloud browser (the owner's session was open there on 20 Dec), or the owner signs in through the app's secure sign-in form. Only pretend money in live checks.
5. Commit to `main`, push, deploy both projects, then live-check on https://marketmind-ai-weld.vercel.app (the owner is usually signed in on his Chrome).
6. Update `docs/FEATURE_STATUS.md`, `docs/ROADMAP.md`, `docs/DATABASE.md` and this file at the end of each phase.
7. Explain results to the owner in simple words; list anything still needing a live check honestly.
