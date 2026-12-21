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
    # Approval (Dec 21): new accounts wait until the owner approves them. NULL = waiting.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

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
    # Phase 7: emergency stop and the extra caps for real-money accounts (in US dollars).
    emergency_stop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    emergency_reason: Mapped[str | None] = mapped_column(String(300))
    emergency_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    live_max_risk_usd: Mapped[float] = mapped_column(Float, nullable=False, default=2.0, server_default="2")
    live_daily_loss_usd: Mapped[float] = mapped_column(Float, nullable=False, default=5.0, server_default="5")
    # Market Mind (Dec 20): three more limits the risk engine checks before every new trade.
    max_drawdown_pct: Mapped[float] = mapped_column(Float, nullable=False, default=5.0, server_default="5")
    max_losing_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    losing_streak_pause_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24, server_default="24")
    max_open_risk_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.5, server_default="0.5")
    # Signals (Dec 21): the balance used to work out sizes for signals placed by hand, and alerts on/off.
    signal_balance: Mapped[float | None] = mapped_column(Float)
    signal_alerts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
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
    live_unlocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # Phase 7: real-money unlock
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("provider IN ('paper','binance','bybit','okx','mt5')", name="ck_accounts_provider"),
        CheckConstraint("environment IN ('demo','live')", name="ck_accounts_env"),
        # Phase 7: 'demo_trading' only on a demo account, 'live_trading' only on a real one, 'paper' only on paper.
        CheckConstraint("access_mode IN ('read_only','paper','demo_trading','live_trading') AND "
                        "(access_mode <> 'live_trading' OR environment = 'live') AND "
                        "(access_mode <> 'demo_trading' OR environment = 'demo') AND "
                        "((access_mode = 'paper') = (provider = 'paper'))", name="ck_accounts_mode"),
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



# ---------------------------------------------------------------- Phase 7: trading, risk engine, journal

class TradeProposal(Base):
    """A trade idea. Nothing reaches a broker unless the risk engine passes it AND it is approved:
    by the user's tap in the app, or (paper/demo only, Fully Autonomous mode) by a passed strategy.
    A chat message can never approve. Real-money ideas always need the user's tap."""

    __tablename__ = "trade_proposals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)  # MarketMind market symbol, e.g. EURUSD, BTC
    side: Mapped[str] = mapped_column(String(4), nullable=False)  # buy | sell
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)  # live price when checked
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    risk_pct: Mapped[float] = mapped_column(Float, nullable=False)
    risk_amount: Mapped[float | None] = mapped_column(Float)  # in the account currency
    quantity: Mapped[float | None] = mapped_column(Float)  # units; MT5 lots are worked out on the PC
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # you | ai | strategy | mind
    activation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("strategy_activations.id", ondelete="SET NULL"))
    mind_activation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("mind_activations.id", ondelete="SET NULL"))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("signals.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="blocked")
    risk_check: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(20))

    __table_args__ = (
        CheckConstraint("side IN ('buy','sell')", name="ck_proposal_side"),
        CheckConstraint("source IN ('you','ai','strategy','mind')", name="ck_proposal_source"),
        CheckConstraint("status IN ('blocked','waiting','approved','placed','failed','rejected','expired')", name="ck_proposal_status"),
        CheckConstraint("decided_by IS NULL OR decided_by IN ('you','autonomous','risk_engine','expired','emergency_stop')",
                        name="ck_proposal_decider"),
        CheckConstraint("(side = 'buy' AND stop_loss < entry_price AND take_profit > entry_price) OR "
                        "(side = 'sell' AND stop_loss > entry_price AND take_profit < entry_price)", name="ck_proposal_stop_side"),
        Index("ix_proposals_user_time", "user_id", "created_at"),
    )


class TradePosition(Base):
    """A trade MarketMind opened. For broker accounts the broker is the source of truth; this row
    is MarketMind's record of what it asked for and what came back."""

    __tablename__ = "trade_positions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    proposal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_proposals.id", ondelete="CASCADE"), nullable=False, unique=True)
    money: Mapped[str] = mapped_column(String(6), nullable=False)  # paper | demo | real
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    broker_symbol: Mapped[str | None] = mapped_column(String(40))
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[float | None] = mapped_column(Float)  # units (paper, crypto) or lots (MT5)
    entry_price: Mapped[float | None] = mapped_column(Float)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    risk_amount: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="opening")
    stop_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_price: Mapped[float | None] = mapped_column(Float)
    close_reason: Mapped[str | None] = mapped_column(String(30))
    pnl: Mapped[float | None] = mapped_column(Float)  # after costs, in the account currency
    costs: Mapped[float | None] = mapped_column(Float)
    broker_refs: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_price: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("money IN ('paper','demo','real')", name="ck_position_money"),
        CheckConstraint("side IN ('buy','sell')", name="ck_position_side"),
        CheckConstraint("status IN ('opening','open','closing','closed','failed')", name="ck_position_status"),
        Index("ix_positions_user_status", "user_id", "status"),
    )


class TradeOrder(Base):
    """Every instruction sent to a broker (or queued for the MT5 connector), with its answer."""

    __tablename__ = "trade_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    position_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_positions.id", ondelete="CASCADE"), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)  # open | close
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    request: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    picked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("action IN ('open','close')", name="ck_order_action"),
        CheckConstraint("status IN ('queued','picked','done','failed','cancelled')", name="ck_order_status"),
        Index("ix_orders_account_status", "account_id", "status"),
    )


class TradeJournal(Base):
    """Every idea, safety check, decision, order, fill and close. Append-only (database trigger)."""

    __tablename__ = "trade_journal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    account_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    position_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    money: Mapped[str | None] = mapped_column(String(6))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (Index("ix_journal_user_time", "user_id", "at"),)


class StrategyActivation(Base):
    """A Strategy Lab test with verdict 'passed', switched on to suggest trades for one account and market."""

    __tablename__ = "strategy_activations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(200), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    rules: Mapped[dict] = mapped_column(JSONB, nullable=False)  # copy of the tested rules
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_candle: Mapped[str | None] = mapped_column(String(40))
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_activations_user", "user_id", "active"),)


# ---------------------------------------------------------------- Market Mind (adaptive multi-strategy engine)

class MindStrategy(Base):
    """A strategy the user added to Market Mind's library from a Strategy Lab test (the ten built-in ones live in code)."""

    __tablename__ = "mind_strategies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    rules: Mapped[dict] = mapped_column(JSONB, nullable=False)
    source_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="SET NULL"))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (Index("ix_mind_strategies_user", "user_id"),)


class MindRun(Base):
    """One evidence study for one market and timeframe = one version of Market Mind's choice table.
    Kept forever (no delete), so older versions can be compared with newer ones."""

    __tablename__ = "mind_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False)  # money, risk, costs, library copy
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    step: Mapped[str | None] = mapped_column(String(120))
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(600))
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    results: Mapped[dict | None] = mapped_column(JSONB)
    verdict: Mapped[str | None] = mapped_column(String(20))
    live_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_mind_runs_user_market", "user_id", "symbol", "timeframe", "created_at"),
        CheckConstraint("status IN ('queued','loading','testing','done','failed')", name="ck_mind_run_status"),
        CheckConstraint("live_allowed = false OR verdict = 'proven'", name="ck_mind_run_live_only_proven"),
    )


class MindActivation(Base):
    """Market Mind watching one market and timeframe for one account. It records a decision every candle;
    it only suggests trades when the newest study for that market is proven, and every idea passes the risk engine."""

    __tablename__ = "mind_activations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="CASCADE"), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_candle: Mapped[str | None] = mapped_column(String(40))
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_mind_activations_user", "user_id", "active"),)


class MindDecision(Base):
    """What Market Mind decided on one candle, and why. Can't be edited or deleted (database trigger)."""

    __tablename__ = "mind_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    activation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    candle: Mapped[str | None] = mapped_column(String(40))
    regime: Mapped[str | None] = mapped_column(String(30))
    confidence: Mapped[float | None] = mapped_column(Float)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)  # idea | no_trade | no_signal | holding | closed | blocked
    config_key: Mapped[str | None] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (Index("ix_mind_decisions_user_time", "user_id", "at"), Index("ix_mind_decisions_activation", "activation_id", "at"))


# ---------------------------------------------------------------- Dec 21: approved users, signals, phone alerts

class PlatformSettings(Base):
    """One row (id 1). Only the owner can change it, on the Admin page."""

    __tablename__ = "platform_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signups_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_users: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    others_real_money: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    signals_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    limit_ai: Mapped[int] = mapped_column(Integer, nullable=False, default=30)        # AI chat questions a day
    limit_academy: Mapped[int] = mapped_column(Integer, nullable=False, default=5)    # Academy items a day
    limit_lab: Mapped[int] = mapped_column(Integer, nullable=False, default=5)        # Strategy Lab tests a day
    limit_mind: Mapped[int] = mapped_column(Integer, nullable=False, default=2)       # Market Mind studies a day
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_platform_one_row"),
        CheckConstraint("max_users BETWEEN 1 AND 10000", name="ck_platform_max_users"),
        CheckConstraint("limit_ai >= 0 AND limit_academy >= 0 AND limit_lab >= 0 AND limit_mind >= 0", name="ck_platform_limits"),
    )


class PushSubscription(Base):
    """A phone or computer that gets alerts (Web Push). Only the browser's public keys are kept."""

    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    p256dh: Mapped[str] = mapped_column(String(200), nullable=False)
    auth: Mapped[str] = mapped_column(String(100), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Signal(Base):
    """A trade signal for placing by hand. Made only from the owner's newest PROVEN Market Mind study for the
    market type right now. The same signal goes to every approved user; each user's size is worked out from
    their own balance and risk. The result (target, stop, strategy exit, time limit) is tracked from prices."""

    __tablename__ = "signals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    candle: Mapped[str] = mapped_column(String(40), nullable=False)  # the closed candle that gave the signal
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit: Mapped[float] = mapped_column(Float, nullable=False)
    size_factor: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)  # 0.5 when the market type reading is only fairly sure
    regime: Mapped[str | None] = mapped_column(String(30))
    confidence: Mapped[float | None] = mapped_column(Float)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    config_key: Mapped[str | None] = mapped_column(String(80))
    strategy_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    max_bars: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    proof: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    take_by: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # too late to enter after this
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    exit_price: Mapped[float | None] = mapped_column(Float)
    result_r: Mapped[float | None] = mapped_column(Float)  # profit or loss in "R" (1R = the risk to the stop), before costs
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_candle: Mapped[str | None] = mapped_column(String(40))

    __table_args__ = (
        Index("uq_signal_candle", "symbol", "timeframe", "candle", unique=True),
        Index("ix_signals_time", "created_at"),
        CheckConstraint("side IN ('buy','sell')", name="ck_signal_side"),
        CheckConstraint("status IN ('open','target','stop','strategy_exit','time_limit','cancelled')", name="ck_signal_status"),
        CheckConstraint("(side = 'buy' AND stop_loss < entry AND take_profit > entry) OR "
                        "(side = 'sell' AND stop_loss > entry AND take_profit < entry)", name="ck_signal_stop_side"),
    )


class SignalResponse(Base):
    """What one user did with a signal: took it or skipped it."""

    __tablename__ = "signal_responses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    signal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("signals.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)  # took | skipped
    size: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # the size shown when they answered
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (
        Index("uq_signal_response", "signal_id", "user_id", unique=True),
        CheckConstraint("action IN ('took','skipped')", name="ck_signal_action"),
    )
