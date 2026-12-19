# Feature Status — Phase 1 (19 Dec 2026)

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
| Tool: live crypto prices (Coinbase public data) | ⏳ Implemented — awaiting live check after deploy (blocked from the build workspace) |
| Tool: web search (Tavily) | ⏳ Implemented — awaiting `TAVILY_API_KEY` |
| Model call log (provider, model, time, tokens, errors) | ✅ Fully implemented |
| Mobile layout (bottom menu, "More" sheet, chat drawer) | ✅ Fully implemented |
| Docker file | ⚠️ Written, not build-tested (Docker isn't running in the build workspace) |
| Market data for forex/stocks/commodities, news, social | ❌ Phase 2 |
| Weekly intelligence, scoring, market regimes | ❌ Phase 3 |
| Academy, Strategy Lab, Brokers, Trading, Risk engine, Journal | ❌ Phases 4–7 |

**Tests:** 44 backend tests pass (auth, security, settings, AI routing, tool loop, every tool). Website builds with no type errors. Full click-through tested in a real browser on desktop and phone with zero errors.
