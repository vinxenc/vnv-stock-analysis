"""vn_stock_decisions: the 20-session outcome

Phase 6 step 1: the outcome moves from 5 sessions and +3% to 20 sessions and the label `top20_20`. `return_5` is
dropped (a 5-session return can be recomputed from `vn_stock_prices`); `return_20` (open of t+1 to close of t+20),
`percentile_20` (0 to 1, a CHECK, `CLAUDE.md`) and `hit10_20` (the forecast deciders' event) are added; `hit` keeps its
name, now means `top20_20`, and is emptied so the outcome job fills every row again, the ones decided before too.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-01 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "vn_stock_decisions"
CHECK = "ck_vn_stock_decisions_percentile_20"


def upgrade() -> None:
    op.drop_column(TABLE, "return_5")
    op.add_column(TABLE, sa.Column("return_20", sa.Float(), nullable=True))
    op.add_column(TABLE, sa.Column("percentile_20", sa.Float(), nullable=True))
    op.add_column(TABLE, sa.Column("hit10_20", sa.Boolean(), nullable=True))
    op.create_check_constraint(CHECK, TABLE, "percentile_20 BETWEEN 0 AND 1")
    op.execute(f"UPDATE {TABLE} SET hit = NULL")


def downgrade() -> None:
    # the 20-session outcomes are lost; the old outcome job fills the 5-session ones again from the stored bars
    op.drop_constraint(CHECK, TABLE, type_="check")
    op.drop_column(TABLE, "hit10_20")
    op.drop_column(TABLE, "percentile_20")
    op.drop_column(TABLE, "return_20")
    op.add_column(TABLE, sa.Column("return_5", sa.Float(), nullable=True))
    op.execute(f"UPDATE {TABLE} SET hit = NULL")
