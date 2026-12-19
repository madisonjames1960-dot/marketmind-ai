# Feature Status — Phase 3 (20 Dec 2026)

| Feature | Status |
|---|---|
| Public home page (what the platform is, before login) | ✅ Fully implemented |
| Sign up, log in, log out, change password | ✅ Fully implemented |
| Login protection (5 wrong tries → 15 min lock), hashed passwords and sessions | ✅ Fully implemented |
| Dashboard (honest empty values — no fake numbers) | ✅ Fully implemented |
| Settings: profile, timezone, currency, AI answer style, experience level | ✅ Fully implemented |
| Operating modes (Research Only active; others locked) | ✅ Fully implemented |
| Risk limit defaults stored (0.25% / 1% / 2% / 5% / 2 positions / no leverage) | ✅ Stored — enforcement is Phase 7 |
| Permanent audit log (cannot be edited or deleted) | ✅ Fully implemented |
| AI chat: threads, history, delete, 10 specialists + coordinator routing | ✅ Fully implemented |
| AI tool system (tool loop for Anthropic and OpenAI, tools shown on each reply) | ✅ Implemented — ⏳ awaiting AI key |
| Tools: settings, platform status, portfolio, trade records, past chats, position-size calculator, preferences | ✅ Fully implemented |
| Tool: live crypto prices (Coinbase public data) | ✅ Live-checked on the deployed site (19 Dec) |
| Model call log (provider, model, time, tokens, errors) | ✅ Fully implemented |
| Mobile layout (bottom menu, "More" sheet, chat drawer) | ✅ Fully implemented |
| Docker file | ⚠️ Written, not build-tested (Docker isn't running in the build workspace) |
| Weekly intelligence, scoring, market regimes | ❌ Phase 3 |
| Academy, Strategy Lab, Brokers, Trading, Risk engine, Journal | ❌ Phases 4–7 |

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
| Schedule: Vercel cron 06:00 + 06:20 UTC daily (07:00 Lagos); Sunday (your timezone) = weekly, Monday = refresh, other days = daily | ✅ Implemented — first scheduled run pending |
| "Update now" builds step by step inside the free data limits (~5 min first time) | ✅ Fully implemented |
| Invalidated ideas flagged + alert; alerts bell | ✅ Fully implemented |
| AI writes the summary from the numbers only; report still builds if AI is down | ✅ Fully implemented |
| 3 new AI tools: weekly outlook, market score explanation, economic calendar (18 tools total) | ✅ Fully implemented |

**Tests:** 95 backend tests pass (auth, security, settings, AI routing, tool loop, every tool). Website builds with no type errors. Full click-through tested in a real browser on desktop and phone with zero errors.
