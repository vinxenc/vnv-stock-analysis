"""seed prices of the symbols added to HOSE, 2024-01-02..2026-12-28

Real daily history (DNSE, adjusted as of 2026-12-28) of the 305 symbols added to data/hose_symbols.csv on 2026-12-28:
the 299 HNX stocks that moved to HOSE that day and 6 new HOSE listings. No bar on a session a symbol did not trade
(2026-12-24 and 25: the HNX stocks were suspended for the move). Before the move the HNX band was 10%, so one-day
changes beyond HOSE's 7% are real there. The file is frozen: an applied migration never runs again, so to load more
data add a new revision and a new file, never edit this one.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-28 16:30:00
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

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED = Path(__file__).parents[2] / "data" / "seeds" / "prices_hnx_2024_2026.json.gz"
BATCH = 5000  # 9 columns x 5000 rows stays under Postgres' 65535 bind parameters per statement


def upgrade() -> None:
    """Fill the missing (symbol, date) rows: one the daily sync already stored is never replaced by the seed's value.

    $ENVIRONMENT=test skips it, like every seed migration (see 0003).
    """
    if os.environ.get("ENVIRONMENT") == "test":
        return
    with gzip.open(SEED, "rt", encoding="utf-8") as file:
        rows = [{**row, "date": dt.date.fromisoformat(row["date"])} for row in json.load(file)]
    prices = sa.Table("vn_stock_prices", sa.MetaData(), autoload_with=op.get_bind())  # as it is at this revision
    for start in range(0, len(rows), BATCH):
        statement = insert(prices).values(rows[start : start + BATCH])
        op.execute(statement.on_conflict_do_nothing(index_elements=["symbol", "date"]))


def downgrade() -> None:
    """Nothing to undo: the rows cannot be told apart from the daily sync's, and downgrading 0001 drops the table."""
