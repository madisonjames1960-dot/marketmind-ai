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
| Database | Neon Postgres "neon-blue-grass", connected to `marketmind-api` via Vercel Storage (env `DATABASE_URL`) |
| Backend env (names only) | ENVIRONMENT=production, COOKIE_SECURE=true, AUTO_MIGRATE=true, CORS_ORIGINS, AI_PROVIDER=auto, GEMINI_API_KEY, TWELVEDATA_API_KEY, FINNHUB_API_KEY, TAVILY_API_KEY, CRON_SECRET, DATABASE_URL (+ Neon's PG* vars) |
| Website env | BACKEND_URL=https://marketmind-api-woad.vercel.app |

The Vercel projects are **not** auto-deploying from Git. Deploy with the Vercel tool `create_deployment` using
`gitSource: {type: "github", org: "madisonjames1960-dot", repo: "marketmind-ai", ref: "main"}`, `target: "production"`, `forceNew: "1"`,
once for `marketmind-api` and once for `marketmind-ai`. Database migrations run automatically on the first request after a deploy (advisory-locked).

## How it is built
- **frontend/**: Next.js 16 + React 19 + Tailwind 4 + TypeScript 5 + lucide icons + Geist font. Dark charcoal/navy, controlled purple accent (`--color-accent #8b7cf6`). The website proxies `/api/*` to the backend (`next.config.ts` rewrites) so the login cookie stays first-party. All API calls go through `src/lib/api.ts` (sends `x-mm-client: web`, needed for CSRF protection).
- **backend/**: FastAPI + SQLAlchemy 2 + Alembic + psycopg 3. Modular monolith: `auth`, `settings_api`, `ai` (orchestrator, providers, tools), `market` (universe, sources, analytics, service), `research` (news/web/social sources), `intelligence` (calendar, sentiment, scoring, report, jobs), `dashboard`.
- Migrations: `backend/alembic/versions/0001…0004`. Always add a new numbered migration; test `upgrade` → `downgrade -1` → `upgrade`.
- Sessions: random token in httpOnly cookie, only its SHA-256 stored. Passwords Argon2. 5 wrong logins → 15 min lock. `audit_events` is append-only (DB trigger).
- AI: provider switchboard (Gemini via OpenAI-compatible endpoint with model fallback; Anthropic; OpenAI). Tool loop up to 6 rounds. 18 tools. Each reply stores which tools ran. Setup mode when no key.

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
| **4 Research Academy** | **NEXT** |
| 5 Strategy Lab (backtests with costs, walk-forward, Monte Carlo) | not started |
| 6 Broker connections (MT5, Binance, Coinbase Advanced, IBKR; read-only + paper first; encrypted credentials; never withdrawal permission) | not started |
| 7 Trading + risk engine + emergency stop + journal | not started |
| 8 Optimisation (strategy health, confidence calibration) | not started |

## Phase 4 — what to build (from the owner's spec)
"MarketMind Academy". The user submits YouTube URLs, PDFs, research papers, text docs, CSV datasets, trading notes, personal strategy explanations.
- YouTube: validate URL → metadata (YouTube Data API, free key) → captions/transcript **only where permitted** (if unavailable, ask the user to paste a transcript; never bypass YouTube access controls) → extract concepts, trading rules, indicator settings, entry/exit logic, risk principles, **unsupported claims** → structured notes → knowledge base.
- Strategy extraction into a structured spec: name, source, source timestamp, market, timeframe, indicators, entry, exit, stop-loss logic, position sizing, risk/reward assumptions, market conditions, limitations. Mark missing parts as missing.
- Never deploy a strategy from a tutorial: it must later pass rule completeness, backtest, costs, out-of-sample, walk-forward, paper trading, risk approval (Phases 5–7).
- Knowledge base with retrieval (pgvector on Neon + an embeddings provider; Gemini has a free embeddings model). Store originals, extracted text, transcripts, chunks, embeddings, source refs, strategy specs.
- AI tools to search the knowledge base and cite the source document/timestamp. Never claim the model "learned" or retrained — knowledge and model weights are separate.
- Security: uploaded files and transcripts are untrusted input (prompt-injection safe), size/type limits, no secrets in chat context.
- Vercel limits: request body ~4.5 MB on functions; for larger PDFs use Vercel Blob (client upload) — check limits before choosing.

## Known limits and gotchas
- Twelve Data free plan: 8 credits/minute, 800/day. A shared per-minute counter in `market_cache` (kind `budget`) prevents going over. Spot silver (XAG/USD) is paid-only, so silver uses the SLV fund.
- Fundamental & macro score part is **not measured** (no macro source). Adding FRED (free key) would let it be measured — ask the owner first.
- Reddit not connected (optional free app keys). X is paid — not connected.
- Vercel Hobby cron runs at most once per day per job; two jobs at 06:00 and 06:20 UTC (07:00 and 07:20 Lagos) — after New York midnight, when the calendar feed switches weeks (`backend/vercel.json`).
- Render/Supabase free slots are used by other projects — don't create databases there.
- The owner's other projects (Forex AI, Workflux, etc.) must never be touched.

## How to work
1. `cd backend && pip install -r requirements-dev.txt` · start Postgres · create `marketmind` + `marketmind_test` DBs (user `marketmind`, password `devpass` locally) · `alembic upgrade head` · `pytest` (95 tests must pass).
2. `cd frontend && npm install && npx tsc --noEmit && npx next build`.
3. Build in small tested steps. Add tests for every feature (backend tests mock all outside services with `httpx.MockTransport`).
4. Check pages in a real browser on desktop and phone width before deploying.
5. Commit to `main`, push, deploy both projects, then live-check on https://marketmind-ai-weld.vercel.app (the owner is usually signed in on his Chrome).
6. Update `docs/FEATURE_STATUS.md`, `docs/ROADMAP.md`, `docs/DATABASE.md` and this file at the end of each phase.
7. Explain results to the owner in simple words; list anything still needing a live check honestly.
