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

Since Phase 7 all four modes can be chosen in Settings. Paper Trading allows only the paper account. Fully Autonomous lets a strategy that passed the Lab approve its own ideas on paper and demo accounts only; real money always needs the user's tap.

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
- Results fill checks 2–5 of the strategy form (`academy/analyse.gates`). A test with verdict Passed can be switched on in Trading (Phase 7) to suggest trades.
- Rule 1 holds: `strategy/` uses market data only, never broker or order code.

## 10. Hosting (free to start)

| Part | Where | Cost |
|---|---|---|
| Website | Vercel | Free |
| Backend | Vercel (Python function, 5-minute limit per request; the website's proxy allows 2 minutes) | Free |
| Original Academy files | Private Vercel Blob store | Free (1 GB) |
| Database | Neon PostgreSQL (with pgvector) | Free |
| Background jobs + Redis (Phase 3+) | Upstash Redis free tier, or a small VPS | Free / ~$5 per month |

Phase 7 chose (with the owner) to stay free: the watchdog is the MT5 connector on his PC (checks in every minute), checks also run when the Trading page is open and from a free cron-job.org pinger. Exchange and MT5 trades keep their stop-loss AT THE BROKER, so they are protected even when MarketMind is asleep. Paper trades are checked against 5-minute candles whenever a check runs, so a stop is never missed, only recorded late. An always-on server (~$5–7/month) is still the better choice before bigger real-money use.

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
- Access modes (database check): `read_only`, `paper` (paper account only), `demo_trading` (demo only, switched on by the user), `live_trading` (real only, after the unlock checklist).


## 11. Trading, risk engine and journal (Phase 7)

```
Idea (you / AI tool propose_trade / passed strategy)
  → risk engine (app/trading/risk.py — plain code, no AI, no I/O)
  → waiting for approval  ── your tap in the app (cookie + CSRF header) ──┐
                          ── Fully Autonomous: strategy, paper/demo only ─┤
  → checked AGAIN with a fresh price at approval                          ┘
  → paper: filled at live price ± half spread + slippage (MarketMind watches stop/target on 5-minute candles)
  → crypto: gateway /v1/trade open_protected: market buy with USDT → stop-loss SELL order at the exchange → read back;
            not there → sold again at once
  → MT5: queued; the PC connector (v2, only if "allow_trading" on the PC) sends the order WITH sl/tp, reads the
         position back, sets the stop once more if missing, else closes; reports the result
  → journal (append-only) at every step
```

- **Risk checks** (all must pass): emergency stop off; mode allows the account; account can trade (paper / demo trading on / real unlocked); fresh balance; market allowed for that account (exchanges: crypto, buy-only; MT5: forex + gold; paper: any market with a live price); safety watcher online (real money, and automatic demo trades); fresh price (crypto ≤ 5 min, others ≤ 20 min); market open; stop/target on the right sides; stop not inside costs and ≤ 20% away; target ≥ 1.5× risk after costs; open trades < max; one trade per market per account; no duplicate idea; no high-impact news for the market's currencies in the next 60 min; daily and weekly loss limits (closed results + open losses, user's time zone); size fits (risk % → only ever made smaller by the loss-limit room, the real-money caps and "no bigger than the account"); smallest broker size.
- **Real money:** unlocked per account only after the checklist (real account, connected and fresh, key can trade and never withdraw, USD/USDT account, ≥ 5 finished paper/demo trades, ≥ 1 finished demo trade on the same broker with its stop confirmed, watcher online, caps set, emergency stop off) plus the password and the typed sentence. Caps: $2 risk a trade, $5 loss a day by default (max $10 / $25; raising needs the password). Every real trade needs the user's tap and a confirm dialog.
- **Emergency stop:** blocks all new trades, cancels waiting ideas and queued MT5 opens, optionally closes all MarketMind trades.
- **Gateway trading** (`gateway/mmgw/trade.py` + `brokers/*_trade.py`): three actions only (`open_protected`, `close`, `status`), USDT spot symbols only, buy-only, hard size cap `GATEWAY_MAX_ORDER_USDT` (default 1000), signed requests only, no withdrawal/transfer/margin/futures code. A lost connection during an order is reported as "unknown result" and is never retried; the user is alerted.
- **The checker** (`app/trading/tick.py`): expires ideas, checks paper trades (crypto every 5 min, others every 15 min to fit the Twelve Data free limit), checks exchange stops and targets, scans switched-on strategies after each candle closes, and warns when the watcher goes offline while real money is unlocked. Runs from the MT5 connector's check-in, the Trading page (`POST /api/trading/refresh`), and the public, rate-limited `GET /api/cron/trading-tick` (no secret; at most once every 50 s).
- **AI:** one trading tool, `propose_trade`, which only creates an idea. `run_tool` refuses any other trading-permission tool. Chat text never approves anything.

## 12. Market Mind — the adaptive multi-strategy engine (Phase 8)

```
Past candles (Strategy Lab history; weekend-break candles left out for forex, gold and shares)
  → market type detector (app/mind/regime.py — plain code, no AI): 10 types + "unclear", with confidence
  → every strategy in the library × 3 nearby settings simulated with costs (Lab engine; next-open entry, stop first)
  → each trade tagged with the market type at its signal candle
  → walk-forward: 8 blocks, last 6 traded one at a time, choices made ONLY from trades that finished before each block
  → compared on the same unseen blocks with: the best single strategy so far (fair rival), each strategy alone,
    not trading, buy and hold (not risk-matched) and the hindsight best (not fair, shown for honesty)
  → verdict: proven only if ≥ 20 trades, profit after costs, wins ≥ 1.2× losses, still profitable with double costs,
    ≥ 4 of 6 blocks profitable, 95% cautious estimate of the average above zero, AND beats the fair rival
  → live (only when switched on in "Watch & log"): newest closed candle → market type → that type's choice
    → its signal → trade idea → the same risk engine as every other idea (§11) → journal + append-only decision log
```

- **Library** (`app/mind/library.py`): trend following, momentum, breakout, pullback, range, mean reversion, reversal, support/resistance, price action, volatility squeeze. The user can add confirmed Strategy Lab rules (`mind_strategies`) without code changes. Crypto, stocks and funds are buy-only.
- **Choice rules** (`app/mind/choose.py`): a strategy is used in a market type only with ≥ 20 past trades there, average ≥ +0.05R after costs, wins ≥ 1.2× losses, a 95% cautious estimate above zero and not losing over its last 10 trades. Otherwise NO TRADE. Confidence 0.25–0.6 → half risk; below 0.25, "unclear" or "abnormal" (also big news in the next 4 h / last hour) → NO TRADE.
- **No quick retuning:** a market can be studied at most about once a day (20 h gap), unless the study method changed (`runner.METHOD_VERSION`). Nothing is promoted automatically: an idea is made only from a `proven` study under 30 days old, for a market the user switched on.
- **Health** (`app/mind/health.py`): drift of market-type mix (PSI > 0.25 warns), study age (> 14 days warns, > 30 stops ideas), picks lost/new/changed since the last study, live results vs what the study expected.
- **Extra risk limits** (in `app/trading/risk.py`, used for every idea, not only Market Mind's): max drawdown from the 90-day peak (default 5%), losing streak pause (3 losses → 24 h), max total open risk (default 0.5%; ideas are made smaller to fit or refused). Loosening any of them needs the password.
- **AI:** read-only tool `get_market_mind`. The AI can explain a study but can never switch Market Mind on or approve anything.
