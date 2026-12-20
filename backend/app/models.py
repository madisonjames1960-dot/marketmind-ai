"""Phase 1 database tables. See docs/DATABASE.md for plain-language notes."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> uuid.UUID:
    return uuid.uuid4()


OPERATING_MODES = ("research", "paper", "approval", "autonomous")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="owner")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    settings: Mapped["UserSettings"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")

    __table_args__ = (
        Index("uq_users_email_lower", func.lower(email), unique=True),
        CheckConstraint("role IN ('owner','admin','member')", name="ck_users_role"),
    )


class UserSettings(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Africa/Lagos")
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    operating_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="research")
    experience_level: Mapped[str] = mapped_column(String(20), nullable=False, default="beginner")
    answer_style: Mapped[str] = mapped_column(String(20), nullable=False, default="simple")
    # Risk defaults for a $100-$300 account. Enforced by the risk engine in Phase 7.
    risk_per_trade_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.25)
    daily_loss_limit_pct: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    weekly_loss_limit_pct: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    monthly_review_pct: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    max_positions: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    leverage_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Phase 7: real-money caps, emergency stop and the PC watcher's last check-in.
    live_max_risk_usd: Mapped[float] = mapped_column(Float, nullable=False, default=2.0, server_default="2")
    live_daily_loss_usd: Mapped[float] = mapped_column(Float, nullable=False, default=5.0, server_default="5")
    trading_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    paused_reason: Mapped[str | None] = mapped_column(String(300))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    watchdog_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=utcnow)

    user: Mapped[User] = relationship(back_populates="settings")

    __table_args__ = (
        CheckConstraint("operating_mode IN ('research','paper','approval','autonomous')", name="ck_settings_mode"),
        CheckConstraint("experience_level IN ('beginner','intermediate','advanced')", name="ck_settings_experience"),
        CheckConstraint("answer_style IN ('simple','detailed')", name="ck_settings_style"),
        CheckConstraint("risk_per_trade_pct > 0 AND risk_per_trade_pct <= 5", name="ck_settings_risk"),
        CheckConstraint("max_positions BETWEEN 1 AND 20", name="ck_settings_positions"),
        CheckConstraint("live_max_risk_usd > 0 AND live_max_risk_usd <= 10", name="ck_settings_live_risk"),
        CheckConstraint("live_daily_loss_usd > 0 AND live_daily_loss_usd <= 25", name="ck_settings_live_daily"),
    )


class SessionToken(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip_address: Mapped[str | None] = mapped_column(String(64))


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (Index("ix_login_attempts_email_time", "email", "created_at"),)


class AuditEvent(Base):
    """Append-only. A database trigger blocks UPDATE and DELETE."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)


class AIAgent(Base):
    __tablename__ = "ai_agents"

    code: Mapped[str] = mapped_column(String(30), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    letter: Mapped[str | None] = mapped_column(String(2))
    role: Mapped[str] = mapped_column(Text, nullable=False)
    live_phase: Mapped[int] = mapped_column(Integer, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AIConversation(Base):
    __tablename__ = "ai_conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    messages: Mapped[list["AIMessage"]] = relationship(back_populates="conversation", cascade="all, delete-orphan", order_by="AIMessage.created_at")

    __table_args__ = (Index("ix_conversations_user_updated", "user_id", "updated_at"),)


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(12), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    agent_code: Mapped[str | None] = mapped_column(String(30), ForeignKey("ai_agents.code"))
    is_setup_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tool_calls: Mapped[list | None] = mapped_column(JSONB)  # which tools the AI used for this reply
    # Set in Python (not by the database) so messages in one transaction keep their real order.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now())

    conversation: Mapped[AIConversation] = relationship(back_populates="messages")

    __table_args__ = (
        Index("ix_messages_conversation_time", "conversation_id", "created_at"),
        CheckConstraint("role IN ('user','assistant')", name="ck_messages_role"),
    )


class ModelInvocation(Base):
    __tablename__ = "model_invocations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    task: Mapped[str] = mapped_column(String(50), nullable=False)
    agent_code: Mapped[str | None] = mapped_column(String(30))
    input_ref: Mapped[str | None] = mapped_column(String(80))
    output_ref: Mapped[str | None] = mapped_column(String(80))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)


class MarketCache(Base):
    """Short-lived cache of market data so we stay inside free API limits.
    Every entry keeps the source's own data time plus when we fetched it."""

    __tablename__ = "market_cache"

    kind: Mapped[str] = mapped_column(String(20), primary_key=True)  # quote | daily | meme
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ResearchSource(Base):
    """Every outside source the research tools return, with its reliability category."""

    __tablename__ = "research_sources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    url: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    title: Mapped[str | None] = mapped_column(String(500))
    publisher: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    excerpt: Mapped[str | None] = mapped_column(Text)
    verification: Mapped[str] = mapped_column(String(30), nullable=False, default="unverified")
    related_symbols: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    found_by: Mapped[str] = mapped_column(String(40), nullable=False)  # news | web_search | social

    __table_args__ = (Index("ix_research_sources_published", "published_at"),)


class WeeklyReport(Base):
    """One intelligence report. kind = weekly (Sunday) | refresh (Monday) | daily."""

    __tablename__ = "weekly_reports"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    week_start: Mapped[str] = mapped_column(String(10), nullable=False, index=True)  # Monday of the target week (YYYY-MM-DD)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    opportunity_found: Mapped[bool] = mapped_column(Boolean, nullable=False)
    coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)  # all 15 sections, numbers from code
    narrative: Mapped[str | None] = mapped_column(Text)  # optional AI wording of the numbers
    narrative_source: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (CheckConstraint("kind IN ('weekly','refresh','daily','manual')", name="ck_reports_kind"),)


class MarketScore(Base):
    """Every score keeps its 7 parts and the exact inputs, so it can be reproduced."""

    __tablename__ = "market_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("weekly_reports.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    asset_class: Mapped[str] = mapped_column(String(20), nullable=False)
    total: Mapped[float | None] = mapped_column(Float)
    coverage_pct: Mapped[float] = mapped_column(Float, nullable=False)
    bias: Mapped[str] = mapped_column(String(10), nullable=False)
    regime: Mapped[str | None] = mapped_column(String(30))
    components: Mapped[dict] = mapped_column(JSONB, nullable=False)
    inputs: Mapped[dict] = mapped_column(JSONB, nullable=False)
    data_time: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (Index("ix_scores_report_symbol", "report_id", "symbol", unique=True), Index("ix_scores_symbol", "symbol"))


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    link: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_notifications_user_time", "user_id", "created_at"),)


# ---------------------------------------------------------------- Phase 4: Academy


class AcademySource(Base):
    """One thing the user added to the Academy: a YouTube video, a file or pasted text.
    The original file (if any) is kept in the private Vercel Blob store; its text lives here."""

    __tablename__ = "academy_sources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # youtube | pdf | text | csv | note
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    url: Mapped[str | None] = mapped_column(String(500))  # YouTube link
    author: Mapped[str | None] = mapped_column(String(200))  # channel / author when known
    filename: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    blob_url: Mapped[str | None] = mapped_column(String(1000))  # private original in Vercel Blob
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    step: Mapped[str | None] = mapped_column(String(120))  # plain words shown under the progress bar
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(600))
    text: Mapped[str | None] = mapped_column(Text)  # extracted text or transcript ([MM:SS] lines for video)
    text_source: Mapped[str | None] = mapped_column(String(40))  # pdf_text | gemini_pdf | gemini_youtube | pasted | file
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # page count, CSV profile, work state
    notes: Mapped[dict | None] = mapped_column(JSONB)  # summary, key ideas, rules, risk principles, unsupported claims
    notes_by: Mapped[str | None] = mapped_column(String(80))  # which AI model wrote the notes
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        Index("ix_academy_sources_user_time", "user_id", "created_at"),
        CheckConstraint("kind IN ('youtube','pdf','text','csv','note')", name="ck_academy_kind"),
        CheckConstraint("status IN ('queued','reading','analysing','indexing','ready','needs_transcript','failed')", name="ck_academy_status"),
    )


class AcademyChunk(Base):
    """A small piece of a source's text, with where it came from (page or video time).
    The search vector (embedding) column is managed with SQL because it uses pgvector."""

    __tablename__ = "academy_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("academy_sources.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str | None] = mapped_column(String(40))  # "page 12" or "12:34"
    seconds: Mapped[int | None] = mapped_column(Integer)  # video time in seconds
    page: Mapped[int | None] = mapped_column(Integer)
    embedded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (Index("ix_academy_chunks_source_seq", "source_id", "seq", unique=True), Index("ix_academy_chunks_user", "user_id"))


class StrategySpec(Base):
    """A strategy written out in a fixed form. Always research only: it cannot be traded
    until it passes the Strategy Lab (Phase 5) and paper trading + risk approval (Phase 7)."""

    __tablename__ = "strategy_specs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("academy_sources.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    fields: Mapped[dict] = mapped_column(JSONB, nullable=False)  # the 12 parts; null = missing
    edited_fields: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)  # parts the user filled in or changed
    completeness_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="research_only")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        Index("ix_strategy_specs_user", "user_id", "created_at"),
        CheckConstraint("status IN ('research_only')", name="ck_strategy_status"),
    )


# ------------------------------------------------------------------ Phase 5: Strategy Lab

class PriceHistory(Base):
    """Past candles saved for the Strategy Lab, so a repeat test is free and gives the same result.
    symbol is a market symbol (EURUSD) or 'csv:<academy source id>' for the user's own CSV file."""

    __tablename__ = "price_history"

    symbol: Mapped[str] = mapped_column(String(60), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)  # 1h | 4h | 1day | file
    t: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float | None] = mapped_column(Float)


class StrategyRules(Base):
    """A strategy form turned into the Lab's building blocks. Each change is a new version.
    Only a version the user confirmed can be tested."""

    __tablename__ = "strategy_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    spec_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_specs.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    rules: Mapped[dict | None] = mapped_column(JSONB)  # null = nothing in the form could be turned into building blocks
    untestable: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)  # parts the Lab can't test, and why
    assumptions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)  # things the AI had to assume
    suggested: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # markets, timeframe
    made_by: Mapped[str] = mapped_column(String(10), nullable=False)  # ai | you
    model: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(Text)  # the user's note to the AI, if any
    spec_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        Index("ix_strategy_rules_spec_version", "spec_id", "version", unique=True),
        CheckConstraint("made_by IN ('ai','you')", name="ck_rules_made_by"),
    )


class BacktestRun(Base):
    """One Strategy Lab test. Every test is kept (there is no delete), so retries stay visible.
    The rules and settings are copied in, so a test still makes sense if the form changes later."""

    __tablename__ = "backtest_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_specs.id", ondelete="SET NULL"))
    rules_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_rules.id", ondelete="SET NULL"))
    strategy_name: Mapped[str] = mapped_column(String(200), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)       # market used for costs and sizes
    data_symbol: Mapped[str] = mapped_column(String(60), nullable=False)  # where the prices come from
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False)         # money, risk, costs, sizes, rules copy
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    step: Mapped[str | None] = mapped_column(String(120))
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(600))
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # work in progress + lease
    results: Mapped[dict | None] = mapped_column(JSONB)
    gates: Mapped[dict | None] = mapped_column(JSONB)
    verdict: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_backtest_runs_user", "user_id", "created_at"),
        Index("ix_backtest_runs_spec", "spec_id", "created_at"),
        CheckConstraint("status IN ('queued','loading','testing','done','failed')", name="ck_backtest_status"),
    )


# ---------------------------------------------------------------- Phase 6: broker connections

BROKER_PROVIDERS = ("paper", "binance", "bybit", "okx", "mt5")


class ConnectedAccount(Base):
    """One broker/exchange account. access_mode stays 'read_only' or 'paper' in Phase 6;
    'live_trading' can only be switched on in Phase 7 after the safety tests pass (DB check)."""

    __tablename__ = "connected_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    environment: Mapped[str] = mapped_column(String(10), nullable=False)  # demo | live
    access_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="read_only")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="awaiting_credentials")
    account_ref_masked: Mapped[str | None] = mapped_column(String(40))
    base_currency: Mapped[str | None] = mapped_column(String(10))
    permissions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # what the broker says the key can do
    capabilities: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # what MarketMind can do with it
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("provider IN ('paper','binance','bybit','okx','mt5')", name="ck_accounts_provider"),
        CheckConstraint("environment IN ('demo','live')", name="ck_accounts_env"),
        # live_trading only on a live account, demo_trading only on a demo account (Phase 7)
        CheckConstraint("access_mode IN ('read_only','paper','demo_trading','live_trading') AND "
                        "(access_mode <> 'live_trading' OR environment = 'live') AND "
                        "(access_mode <> 'demo_trading' OR environment = 'demo') AND "
                        "(access_mode <> 'paper' OR provider = 'paper')", name="ck_accounts_mode"),
        CheckConstraint("status IN ('awaiting_credentials','awaiting_connector','connected','error','disabled')", name="ck_accounts_status"),
    )


class EncryptedCredential(Base):
    """Broker API keys, sealed with the gateway's public key. The main app can seal but
    cannot open them — only the Frankfurt gateway holds the private key."""

    __tablename__ = "encrypted_credentials"

    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), primary_key=True)
    sealed: Mapped[str] = mapped_column(Text, nullable=False)
    key_id: Mapped[str] = mapped_column(String(20), nullable=False)
    api_key_hint: Mapped[str] = mapped_column(String(12), nullable=False)  # last 4 characters, for display only
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ConnectorToken(Base):
    """Token for the Windows MT5 connector. Only a SHA-256 hash is stored."""

    __tablename__ = "connector_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortfolioSnapshot(Base):
    """What the broker reported at one moment. Broker data is the source of truth."""

    __tablename__ = "portfolio_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    currency: Mapped[str] = mapped_column(String(10), nullable=False)
    equity: Mapped[float | None] = mapped_column(Float)
    available: Mapped[float | None] = mapped_column(Float)
    margin_used: Mapped[float | None] = mapped_column(Float)
    unrealized_pl: Mapped[float | None] = mapped_column(Float)
    balances: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    positions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    open_orders: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    checks: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # reconciliation results
    source: Mapped[str] = mapped_column(String(30), nullable=False)

    __table_args__ = (Index("ix_snapshots_account_time", "account_id", "taken_at"),)


class BrokerTrade(Base):
    """Fills read from the broker (history). Never edited by the AI."""

    __tablename__ = "broker_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    broker_trade_id: Mapped[str] = mapped_column(String(80), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    fee: Mapped[float | None] = mapped_column(Float)
    fee_currency: Mapped[str | None] = mapped_column(String(10))
    realized_pl: Mapped[float | None] = mapped_column(Float)
    pl_currency: Mapped[str | None] = mapped_column(String(10))
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="trade")  # trade | deposit | withdrawal (never counted as P/L)

    __table_args__ = (Index("uq_broker_trades", "account_id", "broker_trade_id", unique=True),
                      Index("ix_broker_trades_time", "account_id", "executed_at"))



# ---------------------------------------------------------------- Phase 7: trading, risk, journal

class TradeProposal(Base):
    """A trade idea. Nothing is sent to a broker unless the risk engine approves it AND (for real money)
    the user approves it in the app. A chat message can never approve."""

    __tablename__ = "trade_proposals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)  # MarketMind market symbol
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)  # price when proposed
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    risk_pct: Mapped[float] = mapped_column(Float, nullable=False)
    risk_amount: Mapped[float | None] = mapped_column(Float)  # account currency
    quantity: Mapped[float | None] = mapped_column(Float)  # base units (paper/crypto) — MT5 lots are worked out on the PC
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # user | ai | strategy
    strategy_spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_specs.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    confidence: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="checking")
    risk_check: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(20))  # app_user | autonomous | risk_engine | expired

    __table_args__ = (
        CheckConstraint("side IN ('buy','sell')", name="ck_proposal_side"),
        CheckConstraint("source IN ('user','ai','strategy')", name="ck_proposal_source"),
        CheckConstraint("status IN ('checking','rejected','awaiting_approval','approved','sent','filled','failed','cancelled','expired')",
                        name="ck_proposal_status"),
        CheckConstraint("decided_by IS NULL OR decided_by IN ('app_user','autonomous','risk_engine','expired','emergency_stop')", name="ck_proposal_decider"),
        Index("ix_proposals_user_time", "user_id", "created_at"),
    )


class TradeOrder(Base):
    """One order sent (or queued) to a broker. Never re-sent automatically: an unclear result becomes 'unknown'
    and is settled by the next broker sync."""

    __tablename__ = "trade_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_proposals.id", ondelete="CASCADE"))
    position_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # for close orders
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(10), nullable=False)  # open | close
    client_order_id: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(String(500))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint("action IN ('open','close')", name="ck_order_action"),
        CheckConstraint("status IN ('queued','sent','filled','rejected','failed','unknown','cancelled')", name="ck_order_status"),
    )


class TradePosition(Base):
    """A position MarketMind opened (paper, demo or real). Broker figures win when they differ."""

    __tablename__ = "trade_positions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_proposals.id", ondelete="SET NULL"))
    strategy_spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_specs.id", ondelete="SET NULL"))
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    broker_symbol: Mapped[str | None] = mapped_column(String(40))
    broker_ref: Mapped[str | None] = mapped_column(String(80))  # MT5 ticket / exchange order id
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float | None] = mapped_column(Float)
    risk_amount: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    stop_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_price: Mapped[float | None] = mapped_column(Float)
    pnl: Mapped[float | None] = mapped_column(Float)
    close_reason: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (CheckConstraint("status IN ('open','closing','closed')", name="ck_position_status"),
                      CheckConstraint("side IN ('buy','sell')", name="ck_position_side"))


class JournalEntry(Base):
    """Every trade idea, risk decision, approval, order, fill and close. Append-only (database trigger)."""

    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (Index("ix_journal_user_time", "user_id", "created_at"),)


class StrategyActivation(Base):
    """A tested strategy switched on for one market on one account: it can then create trade ideas."""

    __tablename__ = "strategy_activations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    spec_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_specs.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(6), nullable=False)
    risk_pct: Mapped[float] = mapped_column(Float, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_signal_time: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (Index("uq_activation", "spec_id", "account_id", "symbol", "timeframe", unique=True),)


# ---------------------------------------------------------------- Phase 8: accuracy tracking

class PredictionRecord(Base):
    """A direction call (weekly top pick, AI trade idea, strategy signal) checked later against the real price."""

    __tablename__ = "prediction_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # weekly_pick | ai_idea | strategy_signal
    source_ref: Mapped[str] = mapped_column(String(80), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    bias: Mapped[str] = mapped_column(String(5), nullable=False)  # long | short
    confidence: Mapped[int | None] = mapped_column(Integer)  # 0-100 as stated when made
    start_price: Mapped[float] = mapped_column(Float, nullable=False)
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_price: Mapped[float | None] = mapped_column(Float)
    move_pct: Mapped[float | None] = mapped_column(Float)
    correct: Mapped[bool | None] = mapped_column(Boolean)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("uq_prediction", "source", "source_ref", "symbol", unique=True),
                      CheckConstraint("bias IN ('long','short')", name="ck_prediction_bias"))
