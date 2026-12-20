"""Add the MarketMind Tutor agent to the agents table (the live database was created before it existed)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20 21:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TUTOR = {
    "code": "tutor",
    "name": "MarketMind Tutor",
    "letter": None,
    "role": "Teaches trading and investing from zero, and shows how to use MarketMind step by step, in the simplest words.",
    "live_phase": 1,
}


def upgrade() -> None:
    # Only adds the row when it is missing, so a fresh database (which already got it in 0001) is left as it is.
    op.get_bind().execute(
        sa.text(
            "INSERT INTO ai_agents (code, name, letter, role, live_phase, is_enabled) "
            "VALUES (:code, :name, :letter, :role, :live_phase, true) ON CONFLICT (code) DO NOTHING"
        ),
        TUTOR,
    )


def downgrade() -> None:
    # Saved chat messages point at this row, so it is kept.
    pass
