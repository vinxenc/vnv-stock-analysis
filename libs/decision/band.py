"""The daily price band a symbol traded in on a day, and the largest one-day change that is a real move there.

299 stocks moved from HNX (±10%) to HOSE (±7%) on 2026-12-28, and their history from before the move is in
`vn_stock_prices` (migration 0013). Beyond the band (with a margin to keep a ceiling close) a change is an ex-rights
date on adjusted prices. With HOSE's limit for all, 39% of the 20-session windows of the liquid HNX stocks were
dropped, mostly the strong ones (12% of the dropped rose 20% or more, 1% of the kept).

One rule in two forms that must change together: `max_move` (Python) and `MAX_MOVE_SQL` with `sql_params()`.
"""

import csv
import datetime as dt
from functools import cache
from pathlib import Path

from libs.analysis.gates import CEILING

SYMBOLS_CSV = Path(__file__).parents[2] / "data" / "hose_symbols.csv"
HNX_MOVED = dt.date(2026, 12, 28)  # the first HOSE session of the HNX stocks, their `listed_date` in the CSV
HNX_CEILING = 0.10  # HNX daily price limit
MAX_MOVE = 0.075  # HOSE's ±7% and the margin
HNX_MAX_MOVE = 0.105

# on a row of `vn_stock_prices`: the columns `symbol` and `date` must not be ambiguous where it is used
MAX_MOVE_SQL = (
    "CASE WHEN date < CAST(:hnx_moved AS date) AND symbol = ANY(CAST(:hnx_symbols AS text[]))"
    " THEN CAST(:hnx_max_move AS float8) ELSE CAST(:max_move AS float8) END"
)


@cache
def hnx_symbols() -> frozenset[str]:
    """The stocks that came from HNX: listed on HOSE on the day of the move (no other stock was listed that day)."""
    with SYMBOLS_CSV.open(encoding="utf-8", newline="") as file:
        return frozenset(row["code"] for row in csv.DictReader(file) if row["listed_date"] == HNX_MOVED.isoformat())


def on_hnx(symbol: str, day: dt.date) -> bool:
    return day < HNX_MOVED and symbol in hnx_symbols()


def ceiling(symbol: str, day: dt.date) -> float:
    return HNX_CEILING if on_hnx(symbol, day) else CEILING


def max_move(symbol: str, day: dt.date) -> float:
    """`day` is the day of the change, not the day before it: 2026-12-28 itself is a HOSE session."""
    return HNX_MAX_MOVE if on_hnx(symbol, day) else MAX_MOVE


def sql_params() -> dict:
    """The parameters of `MAX_MOVE_SQL`."""
    return {
        "hnx_moved": HNX_MOVED,
        "hnx_symbols": sorted(hnx_symbols()),
        "hnx_max_move": HNX_MAX_MOVE,
        "max_move": MAX_MOVE,
    }
