from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "MarketMind AI"
    environment: str = "development"  # development | production | test
    database_url: str = "postgresql+psycopg://marketmind:devpass@localhost:5432/marketmind"

    # Sessions
    session_cookie_name: str = "mm_session"
    session_days: int = 7
    cookie_secure: bool = False  # must be True in production (HTTPS)

    # Login protection
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    # Allowed browser origins (comma separated). The frontend normally calls the
    # backend through its own /api proxy, so this only matters for direct calls.
    cors_origins: str = "http://localhost:3000"

    # AI providers — leave keys empty to run in clearly-labelled "setup mode"
    ai_provider: str = "auto"  # auto | anthropic | openai | gemini | none
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    gemini_api_key: str = ""  # free key from aistudio.google.com/apikey
    gemini_model: str = "gemini-2.5-flash"
    ai_timeout_seconds: float = 60.0
    ai_max_history: int = 20

    # Tool services
    tavily_api_key: str = ""
    twelvedata_api_key: str = ""  # forex, metals, stock history (free: 8 requests/min)
    finnhub_api_key: str = ""  # US stock quotes + financial news (free: 60 requests/min)
    reddit_client_id: str = ""  # optional: public Reddit discussions
    reddit_client_secret: str = ""
    cron_secret: str = ""  # Vercel sends "Authorization: Bearer <CRON_SECRET>" to scheduled jobs

    # Academy (Phase 4)
    blob_read_write_token: str = ""  # set automatically when the private Vercel Blob store is connected
    gemini_embedding_model: str = "gemini-embedding-001"
    academy_max_file_mb: int = 25

    # Broker connections (Phase 6). The gateway runs in Frankfurt and is the only place broker keys
    # can be opened. This app only has the PUBLIC key, so it can seal keys but never open them.
    gateway_url: str = ""
    gateway_secret: str = ""  # shared secret used to sign requests to the gateway (32+ characters)
    gateway_public_key: str = ""  # base64 X25519 public key (not secret)
    paper_start_balance: float = 10000.0

    # Phone/computer alerts (Web Push). Make a key pair once; the public key is not secret.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "https://marketmind-ai-weld.vercel.app"

    # Run database upgrades automatically when the server starts (used on Vercel).
    auto_migrate: bool = False

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
