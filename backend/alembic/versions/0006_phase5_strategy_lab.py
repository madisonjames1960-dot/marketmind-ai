"""phase 5 strategy lab: saved price history, rule sets, backtest runs

Revision ID: 0006
Revises: 0005
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "price_history",
        sa.Column("symbol", sa.String(60), nullable=False),
        sa.Column("timeframe", sa.String(8), nullable=False),
        sa.Column("t", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float()),
        sa.PrimaryKeyConstraint("symbol", "timeframe", "t"),
    )
    op.create_table(
        "strategy_rules",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("spec_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("rules", JSONB),
        sa.Column("untestable", JSONB, nullable=False, server_default="[]"),
        sa.Column("assumptions", JSONB, nullable=False, server_default="[]"),
        sa.Column("suggested", JSONB, nullable=False, server_default="{}"),
        sa.Column("made_by", sa.String(10), nullable=False),
        sa.Column("model", sa.String(80)),
        sa.Column("note", sa.Text()),
        sa.Column("spec_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("made_by IN ('ai','you')", name="ck_rules_made_by"),
        sa.ForeignKeyConstraint(["spec_id"], ["strategy_specs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strategy_rules_spec_version", "strategy_rules", ["spec_id", "version"], unique=True)
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("spec_id", sa.UUID()),
        sa.Column("rules_id", sa.UUID()),
        sa.Column("strategy_name", sa.String(200), nullable=False),
        sa.Column("symbol", sa.String(40), nullable=False),
        sa.Column("data_symbol", sa.String(60), nullable=False),
        sa.Column("timeframe", sa.String(8), nullable=False),
        sa.Column("settings", JSONB, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("step", sa.String(120)),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(600)),
        sa.Column("meta", JSONB, nullable=False, server_default="{}"),
        sa.Column("results", JSONB),
        sa.Column("gates", JSONB),
        sa.Column("verdict", sa.String(20)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('queued','loading','testing','done','failed')", name="ck_backtest_status"),
        sa.ForeignKeyConstraint(["spec_id"], ["strategy_specs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rules_id"], ["strategy_rules.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_backtest_runs_user", "backtest_runs", ["user_id", "created_at"])
    op.create_index("ix_backtest_runs_spec", "backtest_runs", ["spec_id", "created_at"])
    # Every test is kept: a test can't be deleted, except when its owner's whole account is deleted.
    op.execute("""
        CREATE OR REPLACE FUNCTION backtest_runs_no_delete() RETURNS trigger AS $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.user_id) THEN RETURN OLD; END IF;
          RAISE EXCEPTION 'Strategy Lab tests are kept and cannot be deleted';
        END $$ LANGUAGE plpgsql""")
    op.execute("CREATE TRIGGER trg_backtest_runs_no_delete BEFORE DELETE ON backtest_runs FOR EACH ROW EXECUTE FUNCTION backtest_runs_no_delete()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_backtest_runs_no_delete ON backtest_runs")
    op.execute("DROP FUNCTION IF EXISTS backtest_runs_no_delete()")
    op.drop_index("ix_backtest_runs_spec", table_name="backtest_runs")
    op.drop_index("ix_backtest_runs_user", table_name="backtest_runs")
    op.drop_table("backtest_runs")
    op.drop_index("ix_strategy_rules_spec_version", table_name="strategy_rules")
    op.drop_table("strategy_rules")
    op.drop_table("price_history")
