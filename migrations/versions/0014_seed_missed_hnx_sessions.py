"""seed the sessions of 2026-12-29..31 the sync missed for the symbols added to HOSE

The 305 symbols of 0013 were merged after the sync had stored these three sessions with the old list, and the sync
never goes back to a stored session. 915 real bars, adjusted as of 2026-12-31, from the sync's own sources (DNSE, else
VNDirect). The file is frozen: an applied migration never runs again, so to load more data add a new revision and a
new file, never edit this one.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-31 17:00:00
"""

import datetime as dt
import gzip
import json
import os
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import insert

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED = Path(__file__).parents[2] / "data" / "seeds" / "prices_hnx_2026_12_31.json.gz"


def upgrade() -> None:
    """Fill the missing (symbol, date) rows: one the daily sync already stored is never replaced by the seed's value.

    $ENVIRONMENT=test skips it, like every seed migration (see 0003).
    """
    if os.environ.get("ENVIRONMENT") == "test":
        return
    with gzip.open(SEED, "rt", encoding="utf-8") as file:
        rows = [{**row, "date": dt.date.fromisoformat(row["date"])} for row in json.load(file)]
    prices = sa.Table("vn_stock_prices", sa.MetaData(), autoload_with=op.get_bind())  # as it is at this revision
    op.execute(insert(prices).values(rows).on_conflict_do_nothing(index_elements=["symbol", "date"]))  # 915 rows


def downgrade() -> None:
    """Nothing to undo: the rows cannot be told apart from the daily sync's, and downgrading 0001 drops the table."""
