# Feature Status — Phase 4 (20 Dec 2026)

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
| Strategy Lab, Brokers, Trading, Risk engine, Journal | ❌ Phases 5–7 |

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
| 7 checks before a strategy could trade; only "rules complete" can pass now; status is always research only (database check) | ✅ Built and tested |
| Search: by meaning (Gemini embeddings + pgvector) and by words (Postgres full text), merged; works with words only if the AI is down | ✅ Built and tested |
| 3 AI tools (21 total): search library with citations, list sources, show strategy form; outputs marked as untrusted | ✅ Built and tested |
| Work is done in small steps while the Academy page is open (each step under the 120-second website limit); free AI limit → waits and retries | ✅ Built and tested |
| Academy page and source page (desktop + phone layout) | ✅ Live-checked Dec 20 signed in, on desktop and at phone width (500 px): Library, Strategies, Search, upload, delete |

**Tests:** 127 backend tests pass (30 new for Phase 4, plus 2 for the AI busy-retry). Website builds with no type errors.

**Live check, Dec 20 (signed in as the owner):** YouTube video, pasted note, small and 5 MB PDF, strategy forms, library search and AI Analyst answers with page/time citations all worked. Two fixes came out of it: the AI now answers from what it found when it runs out of tool rounds, and it retries when Google's AI says it is busy (it returned "503 busy" once). Test items were deleted afterwards; the stop-loss video was kept as an example.
**Still to check:** the first scheduled weekly report (Sunday Dec 20, 06:00 and 06:20 UTC) should appear on the Weekly Outlook page.
