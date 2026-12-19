# Putting MarketMind AI Online (free)

Same free setup as your Forex AI: **Neon** (database) → **Render** (backend) → **Vercel** (website).

## Step 1 — Database (Neon)
1. Create a project at neon.tech called `marketmind`.
2. Copy the **connection string** (starts with `postgresql://`).

## Step 2 — Backend (Render)
1. Push this project to a new private GitHub repo (e.g. `marketmind-ai`).
2. In Render: **New → Blueprint**, pick the repo. It reads `render.yaml`.
3. Fill in:
   - `DATABASE_URL` = Neon connection string
   - `CORS_ORIGINS` = your Vercel address, e.g. `https://marketmind-ai.vercel.app`
   - `ANTHROPIC_API_KEY` = your Claude key (or leave empty for setup mode)
   - Optional: `TAVILY_API_KEY` for web search
4. Deploy. The database tables are created automatically on start.
5. Check `https://<your-render-name>.onrender.com/api/health` shows `"database": "ok"`.

## Step 3 — Website (Vercel)
1. New project from the same repo. **Root directory: `frontend`**.
2. Environment variable: `BACKEND_URL` = your Render address (no slash at the end).
3. Deploy, open the site, create your account.

## After deploy — check these
- Sign up and log in work.
- Ask the AI: "What is Bitcoin's price?" — the reply should show the **Live crypto price** tool chip. This is the live check for the price tool.

## Good to know
- Render's free server sleeps after 15 minutes. The first visit after that can take about 50 seconds.
- Before live trading (Phase 7), the backend must move to an always-on server (~$5–7/month). The risk worker and watchdog need to run all the time.
- Never put keys in the frontend. They go only in Render's environment settings.
