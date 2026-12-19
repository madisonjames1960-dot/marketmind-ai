# External Services MarketMind AI Will Use

"Free tier" means it costs nothing to start. Nothing here is connected yet unless marked.

## Needed now (Phase 1)

| Service | Why | Cost | Status |
|---|---|---|---|
| Google Gemini (free tier) **or** Anthropic (Claude) **or** OpenAI | Real AI answers in chat | Gemini: free with daily limits. Claude/OpenAI: pay per use | Code ready — awaiting your key |
| Vercel | Hosts the website | Free | Awaiting your account |
| Render | Hosts the backend | Free | Awaiting your account |
| Neon | PostgreSQL database | Free | Awaiting your account |

Without an AI key, the chat still works but replies in **"Setup mode"** — a clearly labelled message saying the AI is not connected yet. It never pretends.

## Phase 2 — Market data and research

| Service | Covers | Cost |
|---|---|---|
| Twelve Data or Alpha Vantage | Forex, stocks, ETFs, gold | Free tier |
| Binance / Coinbase public data | Crypto prices (no account needed) | Free |
| CoinGecko | Crypto market info | Free tier |
| DexScreener / Birdeye | Meme coin prices and liquidity | Free tier |
| Finnhub or NewsAPI | Financial news | Free tier |
| Tavily or Brave Search | General web search for the AI | Free tier |
| Reddit API | Public discussions | Free (with limits) |
| X (Twitter) API | Public discussions | Paid — optional, can skip |
| FRED (US Federal Reserve data) | Economic data | Free |

## Phase 3 — Weekly intelligence (built)

| Service | Why | Cost |
|---|---|---|
| Forex Factory public calendar feed (Fair Economy) | Economic calendar | Free, no key |
| Vercel Cron | Runs the report job daily (06:00 and 06:20 UTC) | Free (Hobby: once per day per job) |
| FRED (US Federal Reserve data) — *optional, not yet connected* | Would let the 15-point macro part be measured | Free key |

Redis/Celery were not needed: Vercel Cron + the database-backed rate counter handle scheduling on the free plan.

## Phase 4 — Academy (built)

| Service | Why | Cost |
|---|---|---|
| YouTube oEmbed (`youtube.com/oembed`) | Video title and channel; tells us if a video is private | Free, no key |
| Google Gemini (existing `GEMINI_API_KEY`) | Reads public YouTube videos through Google's official YouTube-link feature (free tier: up to 8 hours of video a day, still a preview feature), reads scanned PDFs, writes study notes and strategy forms | Free tier |
| Gemini embeddings (`gemini-embedding-001`, 768 numbers) | Meaning search | Free tier |
| Vercel Blob (private store `marketmind-academy`, connected to `marketmind-api` → `BLOB_READ_WRITE_TOKEN`) | Keeps original files privately; lets the browser upload files over 4 MB | Free on Hobby: 1 GB storage, 2,000 uploads/month, 10 GB transfer. If passed, Blob stops for 30 days — never charges |
| Neon pgvector extension | Stores search vectors | Included |
| Python `pypdf` | Reads text from PDFs | Free library |
| npm `@vercel/blob` | Browser upload of big files | Free library |

The YouTube Data API key was not needed. Captions are never downloaded or scraped.

## Phase 6 — Brokers

| Broker | Markets | Note |
|---|---|---|
| MetaTrader 5 | Forex, gold, indices | MT5's Python link only runs on Windows. Needs a small Windows server or a bridge service like MetaApi. |
| Binance | Crypto | May be restricted in some countries — check yours. |
| Coinbase Advanced | Crypto | Good API, has sandbox. |
| Interactive Brokers | Stocks, ETFs, futures, options | Needs their gateway program running. |
