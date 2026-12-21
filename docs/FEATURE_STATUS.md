# Feature Status — Phase 8: Market Mind (20 Dec 2026)

| Feature | Status |
|---|---|
| Public home page (what the platform is, before login) | ✅ Fully implemented |
| Sign up, log in, log out, change password | ✅ Fully implemented |
| Login protection (5 wrong tries → 15 min lock), hashed passwords and sessions | ✅ Fully implemented |
| Dashboard (honest empty values — no fake numbers) | ✅ Fully implemented |
| Settings: profile, timezone, currency, AI answer style, experience level | ✅ Fully implemented |
| Operating modes (Research Only, Paper Trading, Approval-Based, Fully Autonomous) | ✅ All four selectable since Phase 7 (live-checked Dec 20) |
| Risk limit defaults (0.25% / 1% / 2% / 5% / 2 positions / no leverage) | ✅ Enforced by the risk engine before every trade (Phase 7) |
| Permanent audit log (cannot be edited or deleted) | ✅ Fully implemented |
| AI chat: threads, history, delete, 10 specialists + coordinator routing | ✅ Fully implemented |
| AI tool system (tool loop for Anthropic and OpenAI, tools shown on each reply) | ✅ Implemented — ⏳ awaiting AI key |
| Tools: settings, platform status, portfolio, trade records, past chats, position-size calculator, preferences | ✅ Fully implemented |
| Tool: live crypto prices (Coinbase public data) | ✅ Live-checked on the deployed site (19 Dec) |
| Model call log (provider, model, time, tokens, errors) | ✅ Fully implemented |
| Mobile layout (bottom menu, "More" sheet, chat drawer) | ✅ Fully implemented |
| Docker file | ⚠️ Written, not build-tested (Docker isn't running in the build workspace) |
| Brokers, Trading, Risk engine, Journal | ❌ Phases 6–7 |

## Phase 2 — Market Research

| Feature | Status |
|---|---|
| Market list: 53 markets across forex, commodities, crypto (incl. meme), stocks, ETFs/index funds, futures/options; each with "can research" and "can trade" | ✅ Fully implemented |
| Research independent of brokers (Rule 1) — automated test blocks market/research code from importing broker or order code | ✅ Fully implemented |
| Crypto + listed meme coin prices and history (Coinbase, no key) | ✅ Fully implemented |
| Meme coin safety check (DexScreener + GoPlus contract checks, no key) | ✅ Live-checked (BONK: picks the real Solana token, warns about 8 copycats) |
| Forex (all 15 pairs) + gold prices and all price history (Twelve Data free plan) | ✅ Live-checked. Spot silver is paid-only, so silver uses the SLV fund. Shared 8-per-minute counter keeps us inside the free limit. |
| US stock & ETF prices + financial news (Finnhub) | ✅ Live-checked |
| Web search for the AI (Tavily) | ✅ Key added — check by asking the AI a current-events question |
| Reddit discussions (official API) | ⏳ Implemented — optional, awaiting Reddit app keys |
| X (Twitter) | ❌ Not connected — paid API |
| Futures & options data | ❌ No free source — needs broker connection (Phase 6) or a paid feed |
| Code-calculated measurements: returns, volatility, daily range, trend, range position | ✅ Fully implemented |
| Free-limit protection: caching + small batches + "last known price" fallback | ✅ Fully implemented |
| Source reliability labels + saved sources (URL, publisher, published/retrieved time); old news marked OLD | ✅ Fully implemented |
| 15 AI tools (7 new) | ✅ Fully implemented |
| Market Intelligence page (tabs, live table, chart + measurements, news, meme checker) | ✅ Fully implemented |

## Phase 3 — Weekly Intelligence

| Feature | Status |
|---|---|
| 100-point score, 7 parts with configurable weights, every part stores points + reason + inputs | ✅ Fully implemented |
| Fundamental & macro part (15 pts) | ⚠️ Not measured — no macro data source yet. Never guessed; total is scaled over measured parts and coverage % shown. Add FRED (free key) later to measure it. |
| Sentiment part | ✅ Headline word counts (rough, reproducible). Social not connected. |
| Market mood (regime): strong bullish/bearish, sideways, high/low volatility, breakout, event-driven — per market, from its own history | ✅ Fully implemented |
| Economic calendar (Forex Factory public feed, no key) linked to the markets each event can move | ✅ Implemented — awaiting live check |
| Weekly report with all 15 sections; each idea has the 13 required fields | ✅ Fully implemented |
| "No sufficiently attractive opportunity" when nothing passes (score ≥ 60, clear bias, no event in 48h, reward/risk after costs ≥ 1.5, not meme/exotic) | ✅ Fully implemented |
| Rolling 7-day vs calendar-week returns shown separately | ✅ Fully implemented |
| Schedule: Vercel cron 06:00 + 06:20 UTC daily (07:00 Lagos); Sunday (your timezone) = weekly, Monday = refresh, other days = daily | ✅ Ran on schedule Dec 20 (one report a morning since the same-day fix) |
| "Update now" builds step by step inside the free data limits (~5 min first time) | ✅ Fully implemented |
| Invalidated ideas flagged + alert; alerts bell | ✅ Fully implemented |
| AI writes the summary from the numbers only; report still builds if AI is down | ✅ Fully implemented |
| 3 new AI tools: weekly outlook, market score explanation, economic calendar (18 tools total) | ✅ Fully implemented |

**Tests:** 95 backend tests pass (auth, security, settings, AI routing, tool loop, every tool). Website builds with no type errors. Full click-through tested in a real browser on desktop and phone with zero errors.

## Phase 4 — Academy

| Feature | Status |
|---|---|
| Add a YouTube link: link checked, title and channel from YouTube oEmbed, private/removed videos refused | ✅ Built and tested |
| Video read by Gemini through Google's official YouTube-link feature, 20-minute pieces, real `[MM:SS]` times; no scraping of captions | ✅ Live-checked Dec 20: a real 5-minute video became Ready with notes, transcript and working time links |
| Video can't be read → "Paste the transcript" (times kept) | ✅ Built and tested |
| Upload PDF, TXT, MD, CSV. Type checked from the file's first bytes, size limits (4 MB direct, 25 MB through the file store) | ✅ Built and tested |
| Text PDFs read by code (pypdf) with page numbers; scanned PDFs (up to 14 MB) read by Gemini | ✅ Built and tested |
| CSV files: rows, columns, ranges and averages worked out by code (no AI) | ✅ Built and tested |
| Paste notes / your own strategy | ✅ Built and tested |
| Private Vercel Blob store keeps originals; browser upload for files over 4 MB uses a short-lived permission for the user's own folder only; deleting a source deletes its file | ✅ Live-checked Dec 20: a 1 KB PDF and a 5 MB PDF both uploaded, were read and became Ready; delete removed the stored file |
| Study notes: summary, key ideas, trading rules, indicator settings, entry/exit, risk principles, claims without proof, markets — each with page or video time | ✅ Built and tested (fake Gemini) |
| Strategy forms: 10 parts, missing parts marked "Missing", completeness % by code, unverified claimed results shown separately, you can fill in or correct parts | ✅ Built and tested |
| 7 checks before a strategy could trade; "rules complete" is checked here, checks 2–5 come from the Strategy Lab; status is always research only (database check) | ✅ Built and tested |
| Search: by meaning (Gemini embeddings + pgvector) and by words (Postgres full text), merged; works with words only if the AI is down | ✅ Built and tested |
| 3 AI tools (21 total): search library with citations, list sources, show strategy form; outputs marked as untrusted | ✅ Built and tested |
| Work is done in small steps while the Academy page is open (each step under the 120-second website limit); free AI limit → waits and retries | ✅ Built and tested |
| Academy page and source page (desktop + phone layout) | ✅ Live-checked Dec 20 signed in, on desktop and at phone width (500 px): Library, Strategies, Search, upload, delete |

**Tests:** 127 backend tests pass (30 new for Phase 4, plus 2 for the AI busy-retry). Website builds with no type errors.

**Live check, Dec 20 (signed in as the owner):** YouTube video, pasted note, small and 5 MB PDF, strategy forms, library search and AI Analyst answers with page/time citations all worked. Two fixes came out of it: the AI now answers from what it found when it runs out of tool rounds, and it retries when Google's AI says it is busy (it returned "503 busy" once). Test items were deleted afterwards; the stop-loss video was kept as an example.
**Scheduled weekly report:** the first one ran on Sunday Dec 20 (built 06:36 UTC). It was built twice because both morning jobs started together; fixed the same day so only one report is built each morning.


## Phase 5 — Strategy Lab

| Feature | Status |
|---|---|
| Strategy Lab page: strategies with complete rules, their latest test and verdict; links from the Academy | ✅ Built and tested, live-checked Dec 20 |
| Rules in fixed building blocks (indicators, compare, crosses above/below, stop-loss, take-profit, trailing stop, time exit, trading hours/days). No AI-written code ever runs | ✅ Built and tested |
| "Write rules with AI": Gemini turns the strategy form into building blocks; code checks them; parts it can't test are listed; you read and confirm before testing. You can also write or edit the rules yourself | ✅ Live-checked Dec 20 (moving average cross example) |
| Past prices: forex, gold and other Twelve Data markets (up to 5,000 candles, daily / 4 hours / 1 hour), crypto from Coinbase (1 hour, 4 hours built from 1 hour, daily), saved and reused for 20 hours; unfinished candles left out | ✅ Twelve Data live-checked Dec 20 (EUR/USD daily, 5,000 candles from 2008). ⏳ Coinbase not yet live-checked |
| Test on your own CSV price file from the Academy (MT5 export, normal date/time, or unix time) | ✅ Built and tested. ⏳ Not yet live-checked |
| Test engine: signal on candle close, trade at next open, stop checked before target, gaps filled at the open, costs on every trade (spread + fee + slippage, optional overnight), size from your risk %, trades too small for the account skipped, no leverage, non-USD prices converted with the previous day's rate | ✅ Built and tested |
| 4 checks: backtest (≥ 30 trades, profit, profit factor ≥ 1.2), costs (profitable at normal costs, 2× costs shown), unseen data (last 30%), walk-forward (8 blocks, 6 tested pieces, nearby settings ±25%, needs 4 of 6 profitable) | ✅ Built and tested |
| Monte Carlo (1,000 reshuffles, warning only) | ✅ Built and tested |
| Verdict: Passed / Mixed / Failed / Too few trades. Results fill checks 2–5 on the strategy form; a test older than the current rules is shown as out of date | ✅ Built and tested |
| Results page: verdict, plain summary, money line with drops, the 4 checks, walk-forward pieces, Monte Carlo spread, costs used, trade list, warnings | ✅ Live-checked Dec 20 on desktop and phone (500 px) |
| Every test is kept (database blocks deleting) | ✅ Built and tested |
| Tests run in small steps while the page is open (up to 3 at a time) | ✅ Built and tested |
| 2 new AI tools (23 total): list tests, explain one test | ✅ Live-checked Dec 20: the AI Analyst read the EUR/USD test and explained it with the right numbers |
| Can a strategy trade? | Since Phase 7: only a test with verdict Passed can be switched on in Trading, and its ideas still pass the risk engine |

**Tests:** 155 backend tests pass (28 new for Phase 5). Website builds with no type errors.

**Live check, Dec 20 (signed in as the owner):** an example note "Example: moving average cross (Strategy Lab check)" was added to the Academy, the AI wrote correct rules (EMA 20/50 cross, 2× ATR stop, 2R target), and one test ran on EUR/USD daily with $10,000 and 0.25% risk: 5,000 real candles, 54 trades, +0.35%, profit factor 1.04, verdict **Failed** (backtest and walk-forward checks failed, costs and unseen-data checks passed). This test stays forever by design. Fixes that came out of it: Google's AI said "busy" (503) and timed out, so the app now moves to the next Gemini model and retries; some layout and wording fixes on phone.


## Phase 6 — Broker connections

| Feature | Status |
|---|---|
| Connections page: guided setup (pick broker → demo or real → key or connector), account cards (status, masked number, equity, open P/L, last update, warnings), sync, pause, remove, new connector code, paper reset | ✅ Live-checked Dec 20 signed in, desktop and phone |
| Paper account (pretend money, $10,000 default, reset to $1k/$10k/$100k) | ✅ Live-checked Dec 20: created, $10,000 shows on Connections, Portfolio and Overview |
| MT5 through the free Windows connector (`/downloads/marketmind-mt5-connector.zip`): account, positions with stop-loss/target, pending orders, 30 days of deals; deposits/withdrawals never counted as profit; demo/real mismatch refused | ✅ Built and tested (connector run end to end against a local server with a stand-in MT5). ⏳ Needs the owner to run it on his PC |
| Binance, Bybit, OKX read-only through the Frankfurt gateway (`marketmind-gateway`, fra1): balances, futures/linear positions with stop-loss, open orders, recent fills, realised P/L | ✅ Built and tested with fake exchange answers. Gateway live in fra1 with its keys set (Dec 20). ⏳ Needs your own read-only keys to see real balances |
| Keys sealed on arrival; main app can't open them; keys that can withdraw refused (and deleted if withdrawal is switched on later); trade-permission warning | ✅ Built and tested |
| Reconciliation: broker is the source of truth; positions opened/closed since last sync, no-stop-loss warning, unreadable parts, currency change | ✅ Built and tested |
| Portfolio page: totals in USD (real / demo + paper split), open P/L, positions (orange when no stop-loss), accounts, crypto exposure, recent history with account filter; non-USD accounts converted with a live forex rate or listed as left out | ✅ Live-checked Dec 20 signed in, desktop and phone |
| Overview: real equity, realised P/L and fees (30 days), open P/L, positions without stop-loss | ✅ Built and tested |
| AI tools: `get_portfolio` and `get_trade_records` now real; new `sync_my_accounts` (24 tools) | ✅ Built and tested. `get_portfolio` live-checked Dec 20 |
| Gateway self-check `GET /api/connections/gateway-check` (fake key → each exchange must answer "key not valid" from Frankfurt) | ✅ Live-checked Dec 20: ok, region fra1, keys match, Binance/Bybit/OKX all reached |
| Placing orders | See Phase 7 |

**Tests:** 175 backend tests (19 new for Phase 6) + 10 gateway tests pass. Website builds with no type errors.


## Phase 7 — Trading, risk engine, emergency stop, journal

| Feature | Status |
|---|---|
| Risk engine in plain code (17 checks: emergency stop, mode, account, fresh balance, market allowed, watcher, fresh price, market open, stop/target sides, stop distance, reward ≥ 1.5× after costs, open trades, one per market, no repeats, news in next hour, daily and weekly loss, size and caps) | ✅ Built and tested (21 tests). Live-checked Dec 20: a stop 97.8% away and a target only 1.1× after costs were both blocked; a proper trade passed all 17 |
| Trading page: new trade (check first, then place), ideas waiting for approval, open trades with close button, strategies, recent trades, 60-second refresh | ✅ Live-checked Dec 20 signed in, desktop and phone |
| Paper trading: filled at the live price with spread and slippage, stop and target watched on 5-minute candles, result after costs | ✅ Live-checked Dec 20: Bitcoin paper trade opened at 46,509.28 and closed by hand at 46,462.8, −$73.28 pretend money (mostly the retail fee in and out) |
| Approvals by tap only; ideas expire (yours 10 min, AI/strategy 2 h); a fresh re-check at approval; no double trades from double taps | ✅ Built and tested |
| AI tool `propose_trade` (only creates an idea) + `get_trading_status`, `get_trade_journal` (27 tools). Chat can never approve | ✅ Built and tested. ⏳ Not tried live in the AI Analyst yet |
| Strategy ideas: a Passed test switched on for one account suggests trades after each candle closes; Fully Autonomous approves its own ideas on paper/demo only | ✅ Built and tested. ⏳ No Passed test in the owner's account yet |
| Emergency stop: blocks new trades, cancels waiting ideas and queued MT5 opens, optional "close all" | ✅ Live-checked Dec 20 on and off |
| Journal page (append-only, database trigger) with Paper / Demo / Real filter | ✅ Live-checked Dec 20: idea, checks, approval, open and close all written in plain words |
| Risk Centre: emergency status, safety watcher, limits, real-money caps ($2 a trade, $5 a day; raise needs password), accounts with demo switch and real-money checklist, free cron-job.org steps | ✅ Live-checked Dec 20 desktop |
| Demo orders on Binance / Bybit / OKX (spot, buy only, market buy then a stop-loss order AT the exchange, read back; sold again if the stop is missing) through the Frankfurt gateway `/v1/trade` | ✅ Built and tested against fake exchanges (16 gateway tests). ⏳ Never run against a real exchange: needs the owner's demo keys with spot trading on (never withdrawals) |
| MT5 orders through connector v2 (asks "Allow trading?" once; order sent with SL/TP; SL read back and set again or the trade closed) | ✅ Built and tested with a fake MT5 (6 tests). ⏳ Needs the owner to install v2, allow trading, turn on Algo Trading, and place a first demo trade |
| Real money: locked per account until the checklist passes + password + typed sentence; every real trade needs a tap and a confirm | ✅ Built and tested. 🔒 Locked for every account; nothing unlocked |
| Background checks without the app open | Free cron-job.org pinger on `GET /api/cron/trading-tick` (owner sets it up; optional). Live-checked: answers `ran: true`, then "too soon" within 50 s |

**Tests:** 227 backend tests (52 new for Phase 7) + 26 gateway tests pass. Website builds with no type errors.

**Live check, Dec 20 (signed in as the owner, pretend money only):** mode switched to Paper Trading, one Bitcoin paper trade placed and closed, emergency stop on and off, mode put back to Research Only. These journal lines stay in his journal by design. Found and fixed: the mode badge in the menu did not change until the next page (now updates at once).

**Known limits:** paper crypto uses Coinbase retail fees (about 0.8% in and out) like the Strategy Lab, so pretend results look worse than an exchange (~0.2%). Real forex trades at 0.25% of a $300 account are usually below one micro lot and will be refused as too small. Trailing stops can't be switched on yet. Strategy exits: exit signal or time limit only.


## Phase 8 — Market Mind (adaptive multi-strategy engine)

| Feature | Status |
|---|---|
| Strategy library: 10 built-in types (trend, momentum, breakout, pullback, range, mean reversion, reversal, support/resistance, price action, volatility squeeze), each with 3 nearby settings; the owner's confirmed Strategy Lab rules can be added without code | ✅ Built and tested |
| Market type detector: 10 types + "unclear", with confidence, direction and volatility, plain code (no AI); big news → "abnormal" | ✅ Live-checked Dec 20 on 6 markets × 2 timeframes |
| Choice by evidence per market type, NO TRADE when nothing qualifies (≥ 20 trades, ≥ +0.05R, wins ≥ 1.2× losses, 95% cautious estimate > 0, not losing lately); half risk when the reading is only fairly sure | ✅ Built and tested (pure noise is never "proven": 0 of 30 random-walk tests) |
| Walk-forward study vs rivals after costs: fair rival (best single strategy so far), each strategy alone, not trading, buy and hold, hindsight best; double-cost check; verdict proven / not better / no edge / too few trades | ✅ Live-checked Dec 20 (results below) |
| Watch & log: switched-on markets make ideas only from a proven study < 30 days old; every decision is kept (append-only) | ✅ Built and tested. ⏳ Not switched on live (no proven study) |
| Health: study age, market-type drift, picks that changed, live vs expected | ✅ Built and tested |
| 3 extra risk limits for every idea: drawdown from peak (5%), pause after 3 losses (24 h), total open risk (0.5%); loosening needs the password | ✅ Built and tested. Live-checked on desktop and phone (500 px) |
| AI tool `get_market_mind` (read only) | ✅ Built and tested |
| Weekend-break candles left out for forex, gold and shares (the price feed sends Saturday/Sunday candles) | ✅ Found in the live check, fixed and re-checked Dec 20. Also affects the Strategy Lab (cleaner data) |

**Tests:** 266 backend tests (39 for Market Mind) + 26 gateway tests pass. Website builds with no type errors.

**Live check, Dec 20 (owner's account, real prices, after costs, 0.25% risk, $300):** 12 studies (EUR/USD, GBP/USD, USD/JPY, Gold, Bitcoin, Ethereum × 4 hours and daily). **None proven**: 11 "too few trades", Gold daily "no edge". Market Mind mostly stayed out. Examples on unseen data: Ethereum 4h — Market Mind 0 trades vs the fair rival −19.3R; Ethereum daily — 0 vs −8.9R; Gold daily — −2.4R (25 trades) vs −26.9R; EUR/USD 4h — 0 vs +1.1R. So it avoided most losses but has **not** shown it can make money: no improvement is claimed. Everything shows NO TRADE.

**Known limits:** strict rules mean it rarely trades; with only ~3 years of 4-hour forex history (Twelve Data free plan) few market types reach 20 trades. A market can be re-studied about once a day. Crypto, stocks and funds are buy-only.


## Dec 21 — Approved users, signals, phone alerts, "I want to trade today"

| Feature | Status |
|---|---|
| Sign-ups wait for the owner's approval (first account on an empty site = owner). Sign-ups on/off, most users allowed, 5 sign-ups an hour from one place | ✅ Built and tested. ⏳ Not live yet |
| Admin page (owner only): approve, block (signs out + emergency stop on), unblock; shows counts only, never keys, chats, files or trades | ✅ Built and tested. ⏳ Not live yet |
| Daily limits for other users (AI questions 30, Academy 5, Lab tests 5, Market Mind studies 2); owner unlimited; shown in Settings | ✅ Built and tested |
| Real money for other users: off by default (owner switch); checklist item + risk engine check | ✅ Built and tested |
| Owner-only: rebuild the shared weekly report, gateway check | ✅ Built and tested |
| Privacy: every private route refuses without an approved sign-in; two-user test tries every page and id both ways | ✅ Tested |
| Signals: only from the owner's newest proven Market Mind study for the market type now; same account-free safety checks (stop side, stop distance, reward ≥ 1.5× risk after costs); NO TRADE = no signal; size per user from their own balance and risk; took/skipped; result followed (target, stop, strategy exit, time limit; stop first on a two-sided candle); record kept for good (trigger) | ✅ Built and tested with made-up prices. ⏳ No live signal yet (no proven study) |
| Alerts: bell + Web Push (VAPID, free); iPhone needs Add to Home Screen | ✅ Built; real encryption tested against a local server. ⏳ Needs the VAPID keys on marketmind-api and a check on a real phone |
| Chat "I want to trade today" (`find_trade_now`): prepares a trade from an open signal on the user's account; Approve / Reject card under the answer (real money asks again); NO TRADE when nothing qualifies | ✅ Built and tested (server). ⏳ Card checked only by build, not yet in a browser |

**Tests:** 297 backend tests + 26 gateway tests pass. Website builds with no type errors. Sign-up → wait → approve → sign-in checked end to end through the website proxy locally.
