# MarketMind AI

AI financial intelligence and trading platform. Built in 8 phases — see `docs/ROADMAP.md`. **Current: Phase 1 done.**

## Folders
- `frontend/` — the website (Next.js). Home page, login, dashboard, AI chat, settings.
- `backend/` — the brain (Python FastAPI). Logins, database, AI coordinator and tools.
- `docs/` — plain-language guides: `ARCHITECTURE.md`, `ROADMAP.md`, `DATABASE.md`, `DEPENDENCIES.md`, `FEATURE_STATUS.md`, `DEPLOY.md`.

## Run it on a computer
1. Database: install PostgreSQL, create a database, copy `backend/.env.example` to `backend/.env` and set `DATABASE_URL`.
2. Backend:
   ```
   cd backend
   pip install -r requirements-dev.txt
   alembic upgrade head
   uvicorn app.main:app --port 8000
   ```
3. Website (new terminal):
   ```
   cd frontend
   npm install
   npm run dev
   ```
4. Open http://localhost:3000

## Run the tests
```
cd backend && pytest
```
Tests need a database called `marketmind_test` (or set `DATABASE_URL`).

## Rules this code must keep
1. Market intelligence never depends on broker accounts and has no path to orders.
2. The AI answers with real tools; tools report "no data" instead of guessing.
3. The risk engine has no AI inside and stop-losses live at the broker.
