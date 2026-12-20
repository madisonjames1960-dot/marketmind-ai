# MarketMind AI — How the System Is Built

This guide explains the system in plain words. Technical names are in brackets for whoever works on the code later.

## 1. The big picture

MarketMind AI has four main parts:

```
 You (phone or computer)
        │
        ▼
 ┌──────────────────────┐
 │  Website (Frontend)  │  What you see: home page, login, dashboard, AI chat
 │  [Next.js + Tailwind]│  Hosted on Vercel (free)
 └──────────┬───────────┘
            │ secure requests (HTTPS + login cookie)
            ▼
 ┌──────────────────────┐
 │  Brain (Backend)     │  Does all the real work: logins, AI chat,
 │  [Python FastAPI]    │  research, scoring, risk checks, trading
 │                      │  Hosted on Vercel (free)     
 └───┬──────────┬───────┘
     │          │
     ▼          ▼
 ┌────────┐  ┌────────────────────────────┐
 │Database│  │ Outside services            │
 │[Postgres│  │ AI models, market data,     │
 │ on Neon]│  │ news                        │
 └────────┘  └────────────────────────────┘
     │
     ├──► Broker gateway [Frankfurt, Vercel] ──► Binance, Bybit, OKX (read-only)
     └──◄ MT5 connector [your Windows PC] ◄── MetaTrader 5 terminal
```

The website never talks to a broker or AI model directly. Everything goes through the backend, so your secret keys never reach your phone or browser.

## 2. Three rules that are never compromised

### Rule 1 — Market intelligence is independent of trading
- The weekly intelligence engine scans the **whole eligible market list** (the instrument registry): forex, gold and other commodities, crypto, meme coins, stocks, ETFs, indices and derivatives.
- It uses **market-data sources** (public APIs, data providers), **not broker accounts**. A market with no connected broker still gets researched, scored and ranked.
- Each instrument has two separate flags: **"can research"** and **"can trade"**. A report can say "Gold is the strongest setup this week, but you have no account that can trade it."
- The intelligence engine has **no code path to orders**. It writes reports and scores; it cannot call the execution section.

### Rule 2 — The AI chat uses real tools, not just words
- The AI answers by **calling tools** that read real data: your settings and risk limits, portfolio, trade records, past chats, market prices, web search. Later: weekly reports, backtests, news, broker accounts.
- Numbers come from tools and Python code. Every reply shows **which tools were used** so you can check.
- Each tool has a permission level: **read** (look up data), **calculate** (Python maths), **workflow** (safe actions like updating preferences). **Trading tools can only create a trade proposal** — they can never send an order directly.
- When a tool has no data (e.g. no broker connected), it says so, and the AI must say so too.
- Tool results from the web are marked as untrusted data, so a web page can never give the AI orders.

### Rule 3 — Trading is safe even if the AI crashes
- The **risk engine is plain Python with no AI in it**. It runs as its own worker process. If the AI provider is down, the risk engine, position monitor and emergency stop still work.
- **Broker-side protection:** every live order is sent **with its stop-loss attached at the broker** (bracket/OCO order) where the broker supports it. If a broker cannot hold a stop-loss for that product, that product is **not traded live**. So even if our whole server goes down, the broker still closes a losing trade at the stop.
- After each fill, the system **checks the stop-loss really exists at the broker**. If it doesn't, the position is closed or the system halts.
- A **watchdog** (heartbeat) checks every minute. If the risk worker stops reporting, autonomous trading pauses automatically and you are alerted.
- Daily/weekly loss limits are checked by the risk engine **before** every order, using broker balances (the broker is the source of truth).

## 3. One app, clear sections (modular monolith)

The backend is **one app** split into clear sections. This keeps hosting cheap and simple. Each section can be moved out on its own later if the app grows.

| Section (folder) | What it does | Phase |
|---|---|---|
| `auth` | Sign up, log in, log out, sessions | 1 ✅ |
| `settings` | Your timezone, currency, operating mode | 1 ✅ |
| `ai` | AI chat + the "model switchboard" that lets us swap AI providers | 1 ✅ (foundation) |
| `audit` | Permanent record of important actions | 1 ✅ |
| `health` | Shows whether the system is working | 1 ✅ |
| `market` | Market data, instrument list (what can be researched vs traded) | 2 ✅ |
| `research` | Web search, news, social media, source checking | 2 ✅ |
| `intelligence` | Weekly report, 100-point market scores, market mood (regime) | 3 ✅ |
| `academy` | YouTube links, PDFs, notes, CSV → study notes, strategy forms, searchable library | 4 ✅ |
| `strategy` | Strategy Lab: testable rules, past prices, backtests with costs, walk-forward, Monte Carlo | 5 ✅ |
| `brokers` | Broker connections (read-only first) | 6 |
| `risk` | Risk engine — the safety guard. **No AI inside it.** | 7 |
| `execution` | Sends orders — only after risk engine says yes | 7 |
| `journal` | Every trade and every rejected idea, recorded | 7 |

## 4. The AI team (multi-agent design)

One **coordinator** (orchestrator) reads your question and calls the right specialist:

- A — Global Market Analyst
- B — Forex & Macro Analyst
- C — Crypto Analyst
- D — Meme Coin Safety Analyst
- E — Stocks & ETF Analyst
- F — Quant / Strategy Analyst
- G — News Analyst
- H — Social Sentiment Analyst
- I — Portfolio & Risk Analyst
- J — Trade Execution Agent (cannot invent trades or skip risk checks)

**Phase 1** builds the coordinator, the chat and the **tool system** with the first real tools (see Rule 2). Each specialist gets more tools as its phase is built (news, scores, backtests, brokers).

**Key rule:** AI writes explanations. **Numbers come from Python code**, not the AI. Scores, risk, position sizes and backtests are all calculated by code that gives the same answer every time.

## 5. The safety chain for a trade (Phase 7)

```
Idea (AI or strategy) → Strategy rules check → Risk engine check → Execution → Journal
                              ✗ stop              ✗ stop
```

- The risk engine is plain code. It works even when the AI is down.
- A chat message alone can never place a live trade.
- Live trading is **off by default** and needs clear confirmation to switch on.
- Withdrawal permissions are never requested from brokers.

## 6. Operating modes

| Mode | What happens |
|---|---|
| Research Only (default) | Analysis and reports. No orders. |
| Paper Trading | Practice trades with fake money. |
| Approval-Based | AI proposes; you approve each trade. |
| Fully Autonomous | System trades inside your risk limits. Locked until all safety tests pass. |

In Phase 1 you can see the mode switch, but only Research Only can be selected. The others unlock as their phases are finished and tested.

## 7. Security

- Passwords are scrambled with Argon2 (a strong one-way method). We never store the real password.
- Login uses a secure cookie the browser's JavaScript cannot read (`httpOnly`).
- Too many wrong logins → that email is locked for 15 minutes.
- Broker keys (Phase 6) are sealed (libsodium sealed box, X25519) the moment they arrive. The main backend holds only the **public** key, so it can seal but never open them. Only the Frankfurt broker gateway holds the private key. The AI chat can never see keys. Keys that can withdraw are refused; if withdrawal is switched on later, the next sync deletes the key.
- Web pages, social posts, documents and video transcripts are treated as **untrusted**. They can never give the AI orders.

## 8. The Academy (Phase 4)

```
Add (YouTube link / file / pasted text)
   → Read:    video → Gemini (official YouTube link, 20-min pieces) · PDF → pypdf (scanned → Gemini) · CSV → code profile
   → Notes:   Gemini writes notes + strategy forms from the text only (text wrapped as untrusted <material>)
   → Search:  text cut into ~1,400-character pieces → Gemini embeddings (pgvector) + Postgres word search
   → Ready:   library page, strategy forms (research only), AI tools that cite page / video time
```

- Work runs in **small steps**: the page calls `POST /api/academy/sources/{id}/process` again and again. Each step does one slow thing (one AI call or one download) so it finishes inside Vercel's limits. A lease in `meta.lease_until` stops two tabs working on the same source. If the page closes, work pauses and continues next time.
- Code, not AI, decides: completeness %, which checks pass, that a strategy can never trade (status `research_only` is enforced by a database check).
- Originals live in a **private** Blob store. Files ≤ 4 MB go through the backend; bigger files go straight from the browser to Blob with a 10-minute permission signed by the backend for `academy/<user id>/` only. The store key never reaches the browser.
- The AI model is never trained on the library. The chat reads it through tools when asked.

## 9. The Strategy Lab (Phase 5)

- Code: `backend/app/strategy/` — `rules.py` (building blocks, checking, plain sentences), `indicators.py` (pure Python), `engine.py` (simulation, checks, walk-forward, Monte Carlo, verdict), `costs.py`, `data.py` (downloads, CSV), `translate.py` (Gemini → rules JSON), `runner.py` (step-by-step work), `service.py`, `router.py` (`/api/lab/...`).
- **No AI code runs.** The AI only fills in fixed building blocks as JSON; `rules.validate()` rejects anything else. The user confirms the rules before a test.
- **No peeking ahead:** decisions use closed candles only; trades fill at the next candle's open; if a candle touches both stop and target, the stop counts; unfinished candles are never saved or used.
- **Step-by-step work** like the Academy: the results page calls `POST /api/lab/runs/{id}/process`; one step downloads one batch of prices or runs the full test. A lease (`meta.lease_until`) stops two tabs working on one test. Twelve Data downloads share the 8-per-minute counter.
- Results fill checks 2–5 of the strategy form (`academy/analyse.gates`). Trading stays off: `can_trade` is false until Phase 7.
- Rule 1 holds: `strategy/` uses market data only, never broker or order code.

## 10. Hosting (free to start)

| Part | Where | Cost |
|---|---|---|
| Website | Vercel | Free |
| Backend | Vercel (Python function, 5-minute limit per request; the website's proxy allows 2 minutes) | Free |
| Original Academy files | Private Vercel Blob store | Free (1 GB) |
| Database | Neon PostgreSQL (with pgvector) | Free |
| Background jobs + Redis (Phase 3+) | Upstash Redis free tier, or a small VPS | Free / ~$5 per month |

When real money and autonomous trading come in (Phase 7), the backend should move to an always-on server (~$5–7/month), because a sleeping server cannot watch open trades. The risk worker and watchdog run there as a separate process from the AI.

## 10. Broker connections (Phase 6)

Why a separate gateway: Binance and Bybit block US servers (tested 20 Dec: Binance 451, Bybit 403 from Vercel `iad1`; all three answer from `fra1`). The main backend stays in the US next to its database; a tiny second Vercel project (`gateway/`) runs in **Frankfurt**.

```
Browser ──(API key typed once)──► Backend [US] ── seals key with gateway PUBLIC key ──► Neon (ciphertext only)
Backend ──signed request {provider, demo/live, sealed key}──► Gateway [Frankfurt]
Gateway ── opens key with PRIVATE key ── GET-only calls ──► Binance / Bybit / OKX
Gateway ──normalised balances, positions, orders, fills──► Backend ──► portfolio_snapshots, broker_trades
MT5 connector [user's Windows PC] ──Bearer connector code──► Backend /api/connector/mt5/push (every minute)
```

- The gateway has **no database access** and stores nothing. It only accepts requests signed with `GATEWAY_SECRET` (HMAC-SHA256 of `timestamp.body`, max 60 s old). It contains only GET calls — no order, transfer or withdrawal code exists in it.
- A key with withdraw permission is refused before any account data is read (Binance `apiRestrictions.enableWithdrawals`, Bybit `Wallet: Withdraw`, OKX `perm` contains `withdraw`).
- The MT5 connector reads from the logged-in MT5 terminal with the official `MetaTrader5` Python package and never calls `order_send`. It never sees the MT5 password. Its code (`mmc_…`) is stored only as a SHA-256 hash; a new code revokes the old one.
- The broker is the source of truth. Each sync stores a snapshot and a reconciliation note: positions opened/closed since last time, positions with no stop-loss at the broker, parts that could not be read, currency changes.
- Accounts can only be `read_only` or `paper` (database check). `live_trading` is added in Phase 7 together with the risk engine.
