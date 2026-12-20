"""Market Mind: adaptive multi-strategy engine (studies, activations, decisions) + three more risk limits

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-20 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # three more risk limits (the risk engine checks them; defaults match the existing 0.25% × 2 positions)
    op.add_column('user_settings', sa.Column('max_drawdown_pct', sa.Float(), server_default='5', nullable=False))
    op.add_column('user_settings', sa.Column('max_losing_streak', sa.Integer(), server_default='3', nullable=False))
    op.add_column('user_settings', sa.Column('losing_streak_pause_hours', sa.Integer(), server_default='24', nullable=False))
    op.add_column('user_settings', sa.Column('max_open_risk_pct', sa.Float(), server_default='0.5', nullable=False))
    op.create_check_constraint('ck_settings_drawdown', 'user_settings', 'max_drawdown_pct >= 1 AND max_drawdown_pct <= 50')
    op.create_check_constraint('ck_settings_streak', 'user_settings', 'max_losing_streak BETWEEN 1 AND 20 AND losing_streak_pause_hours BETWEEN 1 AND 168')
    op.create_check_constraint('ck_settings_open_risk', 'user_settings', 'max_open_risk_pct > 0 AND max_open_risk_pct <= 20')

    op.create_table('mind_strategies',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('rules', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('source_run_id', sa.UUID(), nullable=True),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['source_run_id'], ['backtest_runs.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_mind_strategies_user', 'mind_strategies', ['user_id'])

    op.create_table('mind_runs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('symbol', sa.String(length=40), nullable=False),
        sa.Column('timeframe', sa.String(length=8), nullable=False),
        sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('step', sa.String(length=120), nullable=True),
        sa.Column('progress', sa.Integer(), nullable=False),
        sa.Column('error', sa.String(length=600), nullable=True),
        sa.Column('meta', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('results', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('verdict', sa.String(length=20), nullable=True),
        sa.Column('live_allowed', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('queued','loading','testing','done','failed')", name='ck_mind_run_status'),
        sa.CheckConstraint("live_allowed = false OR verdict = 'proven'", name='ck_mind_run_live_only_proven'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_mind_runs_user_market', 'mind_runs', ['user_id', 'symbol', 'timeframe', 'created_at'])
    op.execute("""
        CREATE OR REPLACE FUNCTION mind_runs_no_delete() RETURNS trigger AS $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.user_id) THEN RETURN OLD; END IF;
          RAISE EXCEPTION 'Market Mind studies are kept and cannot be deleted';
        END $$ LANGUAGE plpgsql""")
    op.execute("CREATE TRIGGER trg_mind_runs_no_delete BEFORE DELETE ON mind_runs FOR EACH ROW EXECUTE FUNCTION mind_runs_no_delete()")

    op.create_table('mind_activations',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('account_id', sa.UUID(), nullable=False),
        sa.Column('symbol', sa.String(length=40), nullable=False),
        sa.Column('timeframe', sa.String(length=8), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('last_candle', sa.String(length=40), nullable=True),
        sa.Column('last_scan_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_note', sa.String(length=300), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('stopped_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['account_id'], ['connected_accounts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_mind_activations_user', 'mind_activations', ['user_id', 'active'])

    op.create_table('mind_decisions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('activation_id', sa.UUID(), nullable=True),
        sa.Column('run_id', sa.UUID(), nullable=True),
        sa.Column('proposal_id', sa.UUID(), nullable=True),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('symbol', sa.String(length=40), nullable=False),
        sa.Column('timeframe', sa.String(length=8), nullable=False),
        sa.Column('candle', sa.String(length=40), nullable=True),
        sa.Column('regime', sa.String(length=30), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('decision', sa.String(length=20), nullable=False),
        sa.Column('config_key', sa.String(length=80), nullable=True),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_mind_decisions_user_time', 'mind_decisions', ['user_id', 'at'])
    op.create_index('ix_mind_decisions_activation', 'mind_decisions', ['activation_id', 'at'])
    op.execute("""
        CREATE OR REPLACE FUNCTION mind_decisions_no_change() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.user_id) THEN RETURN OLD; END IF;
          RAISE EXCEPTION 'Market Mind decisions cannot be changed or deleted';
        END $$ LANGUAGE plpgsql""")
    op.execute("CREATE TRIGGER trg_mind_decisions_no_change BEFORE UPDATE OR DELETE ON mind_decisions "
               "FOR EACH ROW EXECUTE FUNCTION mind_decisions_no_change()")

    op.add_column('trade_proposals', sa.Column('mind_activation_id', sa.UUID(), nullable=True))
    op.create_foreign_key('fk_proposals_mind_activation', 'trade_proposals', 'mind_activations', ['mind_activation_id'], ['id'], ondelete='SET NULL')
    op.drop_constraint('ck_proposal_source', 'trade_proposals', type_='check')
    op.create_check_constraint('ck_proposal_source', 'trade_proposals', "source IN ('you','ai','strategy','mind')")


def downgrade() -> None:
    op.execute("UPDATE trade_proposals SET source = 'strategy' WHERE source = 'mind'")
    op.drop_constraint('ck_proposal_source', 'trade_proposals', type_='check')
    op.create_check_constraint('ck_proposal_source', 'trade_proposals', "source IN ('you','ai','strategy')")
    op.drop_constraint('fk_proposals_mind_activation', 'trade_proposals', type_='foreignkey')
    op.drop_column('trade_proposals', 'mind_activation_id')
    op.execute("DROP TRIGGER IF EXISTS trg_mind_decisions_no_change ON mind_decisions")
    op.execute("DROP FUNCTION IF EXISTS mind_decisions_no_change()")
    op.drop_index('ix_mind_decisions_activation', table_name='mind_decisions')
    op.drop_index('ix_mind_decisions_user_time', table_name='mind_decisions')
    op.drop_table('mind_decisions')
    op.drop_index('ix_mind_activations_user', table_name='mind_activations')
    op.drop_table('mind_activations')
    op.execute("DROP TRIGGER IF EXISTS trg_mind_runs_no_delete ON mind_runs")
    op.execute("DROP FUNCTION IF EXISTS mind_runs_no_delete()")
    op.drop_index('ix_mind_runs_user_market', table_name='mind_runs')
    op.drop_table('mind_runs')
    op.drop_index('ix_mind_strategies_user', table_name='mind_strategies')
    op.drop_table('mind_strategies')
    op.drop_constraint('ck_settings_open_risk', 'user_settings', type_='check')
    op.drop_constraint('ck_settings_streak', 'user_settings', type_='check')
    op.drop_constraint('ck_settings_drawdown', 'user_settings', type_='check')
    op.drop_column('user_settings', 'max_open_risk_pct')
    op.drop_column('user_settings', 'losing_streak_pause_hours')
    op.drop_column('user_settings', 'max_losing_streak')
    op.drop_column('user_settings', 'max_drawdown_pct')
