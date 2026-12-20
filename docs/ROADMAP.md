# MarketMind AI — Build Roadmap

Each phase is finished, tested and working before the next one starts.

| Phase | What gets built | You can… | Status |
|---|---|---|---|
| **1. Foundation** | Home page, sign up/login, dashboard, database, AI chat, settings, logs | Log in, chat with the AI, change settings | ✅ Built and tested |
| 2. Market Research | Market data, web/news/social search, instrument list, source checking | Ask for research and get answers with sources | ✅ Built and tested |
| 3. Weekly Intelligence | 100-point scores, market mood, Sunday report + Monday refresh, alerts | Get a weekly "where to focus" report | ✅ Built and tested |
| 4. Academy | YouTube links, PDFs, notes, CSV → study notes, strategy forms, searchable library | Upload learning material and discuss it | ✅ Built and tested |
| 5. Strategy Lab | Backtests with real costs, unseen-data, walk-forward and Monte Carlo tests | Test a strategy on past data | ✅ Built and tested |
| 6. Broker Connections | MT5 (PC connector), Binance, Bybit, OKX (Frankfurt gateway), paper account — read-only | See real balances and positions | ✅ Built and tested |
| 7. Trading + Risk Engine | Trade ideas, approvals, paper trading, risk engine, emergency stop, journal, demo + locked real-money orders | Paper trade, then demo, then restricted real money after the checklist | ✅ Built and tested |
| 8. Market Mind (adaptive engine) + optimisation | 10-strategy library, market type detector (10 types), choice by evidence per market type with NO TRADE, walk-forward study against single-strategy rivals after costs, strategy health and drift checks, 3 extra risk limits | See which strategy suits which kind of market, and see honestly when nothing does | ✅ Built and tested (no market proven yet, so it says NO TRADE everywhere) |
| Later | AI accuracy tracking, more strategies, more markets | | Not started |

## What each phase needs from you

| Phase | What you need to provide |
|---|---|
| 1 | An AI key (Anthropic or OpenAI) to switch on real AI answers. Hosting accounts (Vercel, Render, Neon) to put it online. |
| 2 | Free market-data and news API keys (list in `DEPENDENCIES.md`). |
| 4 | Nothing new: uses the existing Gemini key and a free private Vercel Blob store (already created). |
| 5 | Nothing new: uses the existing Gemini, Twelve Data and Coinbase (no key) access. |
| 6 | Read-only exchange API keys (never with withdrawal permission), and the MT5 connector running on your Windows PC. |
| 8 | Nothing new. |
| 7 | Nothing new for paper trading. For demo/real: exchange keys with spot trading (never withdrawals), the MT5 connector v2 with trading allowed on your PC, and your own unlock (password + typed sentence) per real account. Optional: a free cron-job.org job (steps in the Risk Centre). |
