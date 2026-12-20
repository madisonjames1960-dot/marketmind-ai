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

The Vercel projects are **not** auto-deploying from Git. Deploy with the Vercel tool `create_deployment` using
`gitSource: {type: "github", org: "madisonjames1960-dot", repo: "marketmind-ai", ref: "main"}`, `target: "production"`, `forceNew: "1"`,
once for `marketmind-api` and once for `marketmind-ai`. Database migrations run automatically on the first request after a deploy (advisory-locked).

## How it is built
- **frontend/**: Next.js 16 + React 19 + Tailwind 4 + TypeScript 5 + lucide icons + Geist font. Dark charcoal/navy, controlled purple accent (`--color-accent #8b7cf6`). The website proxies `/api/*` to the backend (`next.config.ts` rewrites) so the login cookie stays first-party. All API calls go through `src/lib/api.ts` (sends `x-mm-client: web`, needed for CSRF protection).
- **backend/**: FastAPI + SQLAlchemy 2 + Alembic + psycopg 3. Modular monolith: `auth`, `settings_api`, `ai` (orchestrator, providers, tools), `market` (universe, sources, analytics, service), `research` (news/web/social sources), `intelligence` (calendar, sentiment, scoring, report, jobs), `academy` (gemini, blob, extract, analyse, pipeline, search, router), `dashboard`.
- `backend/vercel.json` sets `maxDuration: 300` for `index.py` in code (added 19 Dec after a 60-second timeout) and holds the two crons.
- Migrations: `backend/alembic/versions/0001…0005`. Always add a new numbered migration; test `upgrade` → `downgrade -1` → `upgrade`.
- Sessions: random token in httpOnly cookie, only its SHA-256 stored. Passwords Argon2. 5 wrong logins → 15 min lock. `audit_events` is append-only (DB trigger).
- AI: provider switchboard (Gemini via OpenAI-compatible endpoint with model fallback; Anthropic; OpenAI). Tool loop up to 6 rounds. 21 tools. Each reply stores which tools ran. Setup mode when no key.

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
| **5 Strategy Lab (backtests with costs, walk-forward, Monte Carlo)** | **NEXT** |
| 6 Broker connections (MT5, Binance, Coinbase Advanced, IBKR; read-only + paper first; encrypted credentials; never withdrawal permission) | not started |
| 7 Trading + risk engine + emergency stop + journal | not started |
| 8 Optimisation (strategy health, confidence calibration) | not started |

## Phase 4 — MarketMind Academy (built 19–20 Dec)
- Sources: YouTube link (oEmbed check → Gemini reads the public video through its official YouTube-link input, `videoMetadata` 20-minute pieces, `MEDIA_RESOLUTION_LOW`; can't read → user pastes transcript), PDF/TXT/MD/CSV upload, pasted text. No caption scraping, no YouTube Data API key.
- Pipeline (`app/academy/pipeline.py`): `queued → reading → analysing → indexing → ready` (or `needs_transcript` / `failed`). The page drives it with `POST /api/academy/sources/{id}/process`; each call does ONE slow thing (≤95 s AI call) because the website proxy allows 120 s. 429 from Gemini → `wait_seconds: 60`, up to 6 waits.
- Notes + strategy forms by Gemini (JSON), cleaned by code (`analyse.py`). 10 spec parts; null = missing; completeness and the 7 gates are code. `strategy_specs.status` can only be `research_only` (DB check). The user can edit parts (`PATCH /api/academy/strategies/{id}`).
- Search (`search.py`): pgvector cosine (Gemini `gemini-embedding-001`, 768 dims) + Postgres full text, merged by reciprocal rank. Word search alone if Gemini is down.
- Files: ≤ 4 MB → `POST /api/academy/upload?filename=` (raw body), backend saves the original to Blob. > 4 MB → browser `@vercel/blob/client upload()` with `handleUploadUrl: /api/academy/client-token`; the backend signs a 10-minute client token for `academy/<user id>/` only (same format as @vercel/blob), then `POST /api/academy/sources/file` checks the URL is in our store + the user's folder before reading it.
- AI tools: `search_knowledge_base`, `list_academy_sources`, `get_strategy_spec` (all `untrusted_output`). System prompt says to cite title + page/time and never claim the model "learned".
- AI chat (Phase 1 code, small change in Phase 4): on the last tool round it is told to answer from what it has (no more tools), and a busy reply from the AI service (429/5xx) is retried twice (2 s, 5 s); Gemini then moves to the next model in its list.
- Tests: `backend/tests/test_phase4.py` (30 tests) with a fake Gemini/oEmbed/Blob (`httpx.MockTransport`) and a hand-built PDF.

## Phase 5 — Strategy Lab (next)
Backtests with real fees, spreads and slippage; out-of-sample and walk-forward; Monte Carlo. Input = `strategy_specs` that pass "rules complete" (and CSV data from the Academy where useful). Results must fill gates 2–5 in `analyse.GATES`; keep `can_trade` false until Phase 7. Plan it with the owner first.

## Known limits and gotchas
- Academy work only moves forward while an Academy page is open (no background worker on Vercel Hobby). It resumes when the page is opened again.
- Gemini free tier: YouTube reading is a preview feature (8 h of video/day). Very long videos are read 20 minutes per step, up to 3 hours. Scanned PDFs over 14 MB can't be read by the AI (inline limit). Function responses are limited to ~4.5 MB, so originals can't be downloaded back through the API (they are only kept).
- Vercel Blob Hobby: 1 GB storage, 2,000 uploads a month; if passed, Blob stops for 30 days (no charge).
- Twelve Data free plan: 8 credits/minute, 800/day. A shared per-minute counter in `market_cache` (kind `budget`) prevents going over. Spot silver (XAG/USD) is paid-only, so silver uses the SLV fund.
- Fundamental & macro score part is **not measured** (no macro source). Adding FRED (free key) would let it be measured — ask the owner first.
- Reddit not connected (optional free app keys). X is paid — not connected.
- Vercel Hobby cron runs at most once per day per job; two jobs at 06:00 and 06:20 UTC (07:00 and 07:20 Lagos) — after New York midnight, when the calendar feed switches weeks (`backend/vercel.json`).
- Render/Supabase free slots are used by other projects — don't create databases there.
- The owner's other projects (Forex AI, Workflux, etc.) must never be touched.

## How to work
1. `cd backend && pip install -r requirements-dev.txt` · start Postgres 16 **with pgvector** (`apt install postgresql-16-pgvector`) · create `marketmind` + `marketmind_test` DBs (user `marketmind`, password `devpass`, superuser locally so it can create the extension) · `alembic upgrade head` · `pytest` (127 tests must pass).
2. `cd frontend && npm install && npx tsc --noEmit && npx next build`.
3. Build in small tested steps. Add tests for every feature (backend tests mock all outside services with `httpx.MockTransport`).
4. Check pages in a real browser on desktop and phone width. The build workspace has no local browser (Playwright downloads are blocked), so signed-in pages are checked on the live site, with the owner signing in through the app's secure sign-in form.
5. Commit to `main`, push, deploy both projects, then live-check on https://marketmind-ai-weld.vercel.app (the owner is usually signed in on his Chrome).
6. Update `docs/FEATURE_STATUS.md`, `docs/ROADMAP.md`, `docs/DATABASE.md` and this file at the end of each phase.
7. Explain results to the owner in simple words; list anything still needing a live check honestly.
