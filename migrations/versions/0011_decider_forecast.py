"""vn_stock_decisions: the `forecast` decider kind

Phase 2 step 5b: Chronos-2, TiRex-2 and Kronos-base answer as a new kind of decider, a forecasting model. The CHECK
on `decider` is dropped and recreated with the new value (`CLAUDE.md`: a CHECK, changed only by a migration).

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29 18:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_vn_stock_decisions_decider"


def upgrade() -> None:
    op.drop_constraint(NAME, "vn_stock_decisions", type_="check")
    op.create_check_constraint(
        NAME, "vn_stock_decisions", "decider IN ('llm', 'decision_model', 'tabular', 'forecast')"
    )


def downgrade() -> None:
    # the narrower CHECK would refuse the stored forecast answers: a rollback drops them with their kind
    op.execute("DELETE FROM vn_stock_decisions WHERE decider = 'forecast'")
    op.drop_constraint(NAME, "vn_stock_decisions", type_="check")
    op.create_check_constraint(NAME, "vn_stock_decisions", "decider IN ('llm', 'decision_model', 'tabular')")
