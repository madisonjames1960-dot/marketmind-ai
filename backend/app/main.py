from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.router import router as ai_router
from app.auth.router import router as auth_router
from app.core.config import get_settings
from app.core.logging import RequestLogMiddleware, log, setup_logging
from app.dashboard.router import router as system_router
from app.settings_api.router import router as settings_router
from app.market.router import router as market_router
from app.intelligence.router import router as intelligence_router
from app.academy.router import router as academy_router
from app.brokers.router import router as brokers_router
from app.strategy.router import router as lab_router
from app.trading.router import router as trading_router
from app.mind.router import router as mind_router
from app.admin.router import router as admin_router
from app.admin.me import router as me_router
from app.signals.router import router as signals_router

setup_logging()
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.auto_migrate:
        from app.core.migrate import upgrade_database
        try:
            upgrade_database()
        except Exception:
            log.exception("database upgrade failed")
    yield


app = FastAPI(
    title="MarketMind AI API",
    version="0.7.0 (Phase 7)",
    docs_url=None if settings.is_production else "/api/docs",
    openapi_url=None if settings.is_production else "/api/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(RequestLogMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["content-type", "x-mm-client"],
)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_EXEMPT = {"/api/connector/mt5/push"}
CSRF_EXEMPT_PREFIX = "/api/connector/mt5/"  # the PC connector: no cookie, its own code


@app.middleware("http")
async def security_headers_and_csrf(request: Request, call_next):
    if settings.auto_migrate:
        from starlette.concurrency import run_in_threadpool

        from app.core import migrate
        if not migrate._done:
            try:
                await run_in_threadpool(migrate.upgrade_database)
            except Exception:
                log.exception("database upgrade failed")
                return JSONResponse({"detail": "The database is not ready. Please try again shortly."}, status_code=503)
    # CSRF guard: every change request must come from our own web client,
    # which sends this header. Other websites cannot add it without CORS approval.
    # The MT5 connector on the user's PC is not a browser: it has no cookie and proves itself with its own code.
    if request.method not in SAFE_METHODS and request.url.path.startswith("/api/") and request.url.path not in CSRF_EXEMPT \
            and not request.url.path.startswith(CSRF_EXEMPT_PREFIX):
        if request.headers.get("x-mm-client") != "web":
            return JSONResponse({"detail": "Request blocked for security reasons."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "input"
    msg = first.get("msg", "Invalid input").replace("Value error, ", "")
    if field == "email":
        msg = "Please enter a valid email address."
    return JSONResponse({"detail": f"{msg}" if field == "email" else f"{field.replace('_', ' ').capitalize()}: {msg}"}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error", extra={"extra_fields": {"path": request.url.path}})
    return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)


for r in (auth_router, settings_router, ai_router, system_router, market_router, intelligence_router, academy_router, lab_router, brokers_router, trading_router, mind_router, admin_router, me_router, signals_router):
    app.include_router(r, prefix="/api")
