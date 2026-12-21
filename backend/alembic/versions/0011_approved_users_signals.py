"""Approved users, platform settings, signals and phone alerts (Dec 21)

- users.approved_at / approved_by: new accounts wait for the owner's approval.
- The owner is picked once here: the account with the most Market Mind studies, then the most activity, then the oldest.
  Every other account that already exists becomes a member and WAITS for the owner's approval (nothing is deleted).
- platform_settings (one row), push_subscriptions, signals, signal_responses, trade_proposals.signal_id,
  user_settings.signal_balance / signal_alerts.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-21 10:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()


def upgrade() -> None:
    op.add_column("users", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("approved_by", UUID, nullable=True))
    bind = op.get_bind()
    owner = bind.execute(sa.text(
        "SELECT u.id FROM users u ORDER BY "
        "(SELECT count(*) FROM mind_runs m WHERE m.user_id = u.id) DESC, "
        "(SELECT count(*) FROM audit_events a WHERE a.user_id = u.id) DESC, u.created_at ASC LIMIT 1")).scalar()
    if owner is not None:
        bind.execute(sa.text("UPDATE users SET role = 'owner', approved_at = now() WHERE id = :o"), {"o": owner})
        bind.execute(sa.text("UPDATE users SET role = 'member', approved_at = NULL WHERE id <> :o"), {"o": owner})

    op.create_table(
        "platform_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("signups_open", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("max_users", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("others_real_money", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("signals_on", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("limit_ai", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("limit_academy", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("limit_lab", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("limit_mind", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_platform_one_row"),
        sa.CheckConstraint("max_users BETWEEN 1 AND 10000", name="ck_platform_max_users"),
        sa.CheckConstraint("limit_ai >= 0 AND limit_academy >= 0 AND limit_lab >= 0 AND limit_mind >= 0", name="ck_platform_limits"),
    )
    bind.execute(sa.text("INSERT INTO platform_settings (id) VALUES (1)"))

    op.create_table(
        "push_subscriptions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False, unique=True),
        sa.Column("p256dh", sa.String(200), nullable=False),
        sa.Column("auth", sa.String(100), nullable=False),
        sa.Column("user_agent", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_push_subscriptions_user_id", "push_subscriptions", ["user_id"])

    op.create_table(
        "signals",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("symbol", sa.String(40), nullable=False),
        sa.Column("timeframe", sa.String(8), nullable=False),
        sa.Column("candle", sa.String(40), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("entry", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=False),
        sa.Column("take_profit", sa.Float(), nullable=False),
        sa.Column("size_factor", sa.Float(), nullable=False, server_default="1"),
        sa.Column("regime", sa.String(30)),
        sa.Column("confidence", sa.Float()),
        sa.Column("run_id", UUID),
        sa.Column("config_key", sa.String(80)),
        sa.Column("strategy_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("max_bars", sa.Integer()),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("proof", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("take_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("exit_price", sa.Float()),
        sa.Column("result_r", sa.Float()),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("last_checked_candle", sa.String(40)),
        sa.CheckConstraint("side IN ('buy','sell')", name="ck_signal_side"),
        sa.CheckConstraint("status IN ('open','target','stop','strategy_exit','time_limit','cancelled')", name="ck_signal_status"),
        sa.CheckConstraint("(side = 'buy' AND stop_loss < entry AND take_profit > entry) OR "
                           "(side = 'sell' AND stop_loss > entry AND take_profit < entry)", name="ck_signal_stop_side"),
    )
    op.create_index("uq_signal_candle", "signals", ["symbol", "timeframe", "candle"], unique=True)
    op.create_index("ix_signals_time", "signals", ["created_at"])
    # A signal's record can't be rewritten or removed once it has a result: only open signals may change.
    bind.execute(sa.text("""
        CREATE OR REPLACE FUNCTION signals_keep_record() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Signals are a permanent record and cannot be deleted.'; END IF;
          IF OLD.status <> 'open' THEN RAISE EXCEPTION 'A finished signal cannot be changed.'; END IF;
          IF NEW.entry <> OLD.entry OR NEW.stop_loss <> OLD.stop_loss OR NEW.take_profit <> OLD.take_profit
             OR NEW.side <> OLD.side OR NEW.symbol <> OLD.symbol OR NEW.candle <> OLD.candle THEN
            RAISE EXCEPTION 'A signal''s prices cannot be changed.';
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql;
        CREATE TRIGGER signals_keep_record BEFORE UPDATE OR DELETE ON signals
          FOR EACH ROW EXECUTE FUNCTION signals_keep_record();
    """))

    op.create_table(
        "signal_responses",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("signal_id", UUID, sa.ForeignKey("signals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("size", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("action IN ('took','skipped')", name="ck_signal_action"),
    )
    op.create_index("uq_signal_response", "signal_responses", ["signal_id", "user_id"], unique=True)

    op.add_column("trade_proposals", sa.Column("signal_id", UUID, sa.ForeignKey("signals.id", ondelete="SET NULL"), nullable=True))
    op.add_column("user_settings", sa.Column("signal_balance", sa.Float(), nullable=True))
    op.add_column("user_settings", sa.Column("signal_alerts", sa.Boolean(), nullable=False, server_default=sa.text("true")))


def downgrade() -> None:
    op.drop_column("user_settings", "signal_alerts")
    op.drop_column("user_settings", "signal_balance")
    op.drop_column("trade_proposals", "signal_id")
    op.drop_index("uq_signal_response", table_name="signal_responses")
    op.drop_table("signal_responses")
    op.execute("DROP TRIGGER IF EXISTS signals_keep_record ON signals")
    op.execute("DROP FUNCTION IF EXISTS signals_keep_record()")
    op.drop_index("ix_signals_time", table_name="signals")
    op.drop_index("uq_signal_candle", table_name="signals")
    op.drop_table("signals")
    op.drop_index("ix_push_subscriptions_user_id", table_name="push_subscriptions")
    op.drop_table("push_subscriptions")
    op.drop_table("platform_settings")
    # Everyone who could sign in before keeps their role; waiting accounts are not approved by going back.
    op.drop_column("users", "approved_by")
    op.drop_column("users", "approved_at")
