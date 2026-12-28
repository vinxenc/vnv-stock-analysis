"""The outcome of a decision, defined once (docs/plans/phase-6-20-session-horizon.md, step 1; Phase 2 step 6 built the
first, 5-session form; the feature panel reuses it).

`t+HORIZON` is the HORIZON-th market session after `t`: the HORIZON-th distinct date after `t` in `vn_stock_prices`, all
symbols. Every decision gets three answers, buy or skip alike (they say what the price did, not whether the decision was
right):

- `return_20`: bought at the open of t+1 (the first price a decision taken after the close can get), sold at the close
  of t+HORIZON.
- `hit` is the label `top20_20`: `return_20` is above the 80th percentile of the session's universe (more than
  `1 - TOP_SHARE` of the other symbols returned less, `percentile_20`), or at least `BIG_MOVE`.
- `hit10_20`: `close(t+HORIZON) >= close(t) * (1 + TARGET_FORECAST)`, the event the forecast deciders answer (they
  forecast closes only, from the close of t).

The universe of t is the screen's (`scripts/vn_stock_screen.py`, replayed by `panel.replay`): a traded bar on t and an
average `close × volume` over the symbol's last TURNOVER_SESSIONS rows up to t of at least MIN_TURNOVER. `_FILL` also
counts every symbol decided on t: the screen kept it, even if bars re-stored since (adjusted for a dividend) now put it
just under MIN_TURNOVER. Only the symbols with an outcome (the rules below) are ranked.

The rank of a symbol depends on the others of its session, so a bar stored late (a backfill) can change labels already
filled, and a bar re-stored with a move beyond the band can break a window already filled. `_FILL` therefore recomputes
every due decision of the last REFRESH_SESSIONS stored sessions on each run and writes the ones that changed, emptying
an outcome whose window no longer qualifies; an older decision is final, filled or not.

The label has two forms that must change together: `_FILL` (SQL, the decisions) and `outcome` plus `rank` (Python, the
feature panel, whose 34,000 rows the SQL would not scale to). `tests/libs/decision/test_panel.py` checks that both give
the same answer on every rule.
"""

import datetime as dt
from collections.abc import Callable, Mapping
from decimal import Decimal
from itertools import pairwise
from typing import NamedTuple

from sqlalchemy import Connection, text

from libs.constants import MIN_TURNOVER, TURNOVER_SESSIONS
from libs.db.models import Price
from libs.decision import band

HORIZON = 20
TOP_SHARE = Decimal("0.2")  # top20_20: the top 20% of the session's universe ...
BIG_MOVE = Decimal("0.20")  # ... or at least +20%
TARGET_FORECAST = Decimal("0.10")  # hit10_20
REFRESH_SESSIONS = 2 * HORIZON  # a decision is due HORIZON sessions after t, then refreshed for HORIZON more

# the oldest and the newest of the last REFRESH_SESSIONS stored sessions
_RANGE = text(
    "SELECT min(date), max(date)"
    " FROM (SELECT DISTINCT date FROM vn_stock_prices ORDER BY date DESC LIMIT :refresh) AS recent"
)

# A symbol has an outcome only when it has a bar on t and on each of the HORIZON sessions after it, none of them moving
# beyond the band (`libs/decision/band.py`: an ex-rights date on adjusted prices, where t and t+HORIZON are adjusted as
# of different days) from the bar before: counting those bars in (t, t+HORIZON] checks both at once. The working days of
# the holiday calendar in (t, t+HORIZON] must number HORIZON too: a session the sync missed for every symbol is absent
# from the stored dates, which would stretch the window by one. The returns and the rank are computed in numeric, so a
# return exactly on a bound is a hit and the Python form gives the same answer.
_LABELS = f"""
WITH pending AS (  -- every decision still refreshed, with its stored outcome (the snapshot before the UPDATE)
    SELECT date, symbol, model_name, hit FROM vn_stock_decisions WHERE date >= CAST(:first AS date)
),
sessions AS (
    SELECT date, row_number() OVER (ORDER BY date) AS n
    FROM (SELECT DISTINCT date FROM vn_stock_prices WHERE date >= (SELECT min(date) FROM pending)) AS dates
),
days AS (
    SELECT s_start.date AS t, s_next.date AS t_next, s_end.date AS t_end
    FROM (SELECT DISTINCT date FROM pending) AS decided
    JOIN sessions s_start ON s_start.date = decided.date
    JOIN sessions s_next ON s_next.n = s_start.n + 1
    JOIN sessions s_end ON s_end.n = s_start.n + :horizon
    WHERE s_end.date <= CAST(:last AS date)  -- a session stored after _RANGE is beyond the calendar: a later run's
),
complete AS (
    SELECT days.* FROM days
    WHERE (
        SELECT count(*) FROM unnest(CAST(:working_days AS date[])) AS working(day)
        WHERE working.day > days.t AND working.day <= days.t_end
    ) = :horizon
),
bars AS (
    SELECT symbol, date, open, close, volume, {band.MAX_MOVE_SQL} AS max_move,
        close / lag(close) OVER (PARTITION BY symbol ORDER BY date) - 1 AS change,
        avg(close * volume) OVER (
            PARTITION BY symbol ORDER BY date ROWS BETWEEN {TURNOVER_SESSIONS - 1} PRECEDING AND CURRENT ROW
        ) AS turnover
    FROM vn_stock_prices
),
universe AS (
    SELECT complete.*, start.symbol, start.close AS base
    FROM complete JOIN bars start ON start.date = complete.t
    WHERE (start.volume > 0 AND start.turnover >= :min_turnover)
       OR EXISTS (SELECT 1 FROM pending WHERE pending.date = complete.t AND pending.symbol = start.symbol)
),
whole AS (
    SELECT universe.t, universe.symbol
    FROM universe
    JOIN bars ON bars.symbol = universe.symbol AND bars.date > universe.t AND bars.date <= universe.t_end
    WHERE abs(bars.change) <= bars.max_move
    GROUP BY universe.t, universe.symbol
    HAVING count(*) = :horizon
),
known AS (
    SELECT universe.t, universe.symbol,
        finish.close::numeric / entry.open::numeric - 1 AS return_20,
        finish.close::numeric / universe.base::numeric - 1 AS move_20
    FROM universe
    JOIN whole ON whole.t = universe.t AND whole.symbol = universe.symbol
    JOIN bars entry ON entry.symbol = universe.symbol AND entry.date = universe.t_next
    JOIN bars finish ON finish.symbol = universe.symbol AND finish.date = universe.t_end
),
ranked AS (
    SELECT t, symbol, return_20, move_20,
        rank() OVER (PARTITION BY t ORDER BY return_20) - 1 AS below,
        count(*) OVER (PARTITION BY t) - 1 AS others
    FROM known
),
labels AS (
    SELECT t, symbol,
        return_20::float8 AS return_20,
        CASE WHEN others = 0 THEN 0 ELSE below::float8 / others END AS percentile_20,
        below > (1 - CAST(:top_share AS numeric)) * others OR return_20 >= CAST(:big_move AS numeric) AS hit,
        move_20 >= CAST(:target_forecast AS numeric) AS hit10_20,
        move_20::float8 AS move_20
    FROM ranked
)"""

_FILL = text(
    _LABELS
    + """,
target AS (  -- every due decision with its outcome now: none (all null) when its window no longer qualifies
    SELECT pending.date, pending.symbol, pending.model_name, pending.hit AS before,
        labels.return_20, labels.percentile_20, labels.hit, labels.hit10_20
    FROM pending
    JOIN days ON days.t = pending.date
    LEFT JOIN labels ON labels.t = pending.date AND labels.symbol = pending.symbol
),
written AS (
    UPDATE vn_stock_decisions AS d
    SET return_20 = target.return_20, percentile_20 = target.percentile_20, hit = target.hit,
        hit10_20 = target.hit10_20
    FROM target
    WHERE (d.date, d.symbol, d.model_name) = (target.date, target.symbol, target.model_name)
      AND (d.return_20, d.percentile_20, d.hit, d.hit10_20)
          IS DISTINCT FROM (target.return_20, target.percentile_20, target.hit, target.hit10_20)
    RETURNING target.before, target.hit
)
SELECT
    (SELECT count(*) FROM written WHERE before IS NULL) AS filled,
    (SELECT count(*) FROM written WHERE before IS NOT NULL AND hit IS NOT NULL) AS refreshed,
    (SELECT count(*) FROM written WHERE before IS NOT NULL AND hit IS NULL) AS cleared,
    (SELECT count(*) FROM target WHERE hit IS NULL) AS left_empty
"""
)

# The labels of every symbol of the universe of every decided session whose window is stored: the session's base rate
# for the report of Phase 2 step 9, from the same rules as the decisions' own labels.
_UNIVERSE = text(_LABELS + "\nSELECT t, symbol, hit, hit10_20, return_20, move_20 FROM labels")


class Counts(NamedTuple):
    filled: int  # empty before, filled now
    refreshed: int  # filled before, changed by a bar stored since (the session's ranking moved)
    cleared: int  # filled before, emptied: a bar stored since breaks its window (a move beyond the band)
    left_empty: int  # due, empty after the run: a missing bar or session, a move beyond the band


def fill_outcomes(connection: Connection, is_working_day: Callable[[dt.date], bool]) -> Counts:
    """Fill, or refresh, `return_20`, `percentile_20`, `hit` and `hit10_20` of every decision of the last
    REFRESH_SESSIONS stored sessions whose outcome is known.

    `is_working_day` is the holiday calendar (the script passes `scripts.vn_holiday`'s); it only guards against a
    missing session: t+HORIZON itself is counted in the stored dates.
    """
    first, last = connection.execute(_RANGE, {"refresh": REFRESH_SESSIONS}).one()
    return Counts(*connection.execute(_FILL, _params(first, last, is_working_day)).one())


class Known(NamedTuple):
    hit: bool  # top20_20
    hit10_20: bool
    return_20: float  # from the open of t+1
    move_20: float  # close of t+HORIZON over close of t, minus 1: what the forecast deciders forecast


def universe_labels(
    connection: Connection, is_working_day: Callable[[dt.date], bool]
) -> dict[tuple[dt.date, str], Known]:
    """(t, symbol) -> its labels and returns for every symbol of the universe of every decided session whose window
    is stored, recomputed now, decided or not: a session's base rate is the share of its universe that is a hit."""
    first, last = connection.execute(
        text("SELECT (SELECT min(date) FROM vn_stock_decisions), (SELECT max(date) FROM vn_stock_prices)")
    ).one()
    if first is None or last is None:
        return {}
    rows = connection.execute(_UNIVERSE, _params(first, last, is_working_day))
    return {(t, symbol): Known(*known) for t, symbol, *known in rows}


def _params(first: dt.date | None, last: dt.date | None, is_working_day: Callable[[dt.date], bool]) -> dict:
    days = [first + dt.timedelta(days=i) for i in range((last - first).days + 1)] if first and last else []
    return {
        "horizon": HORIZON,
        **band.sql_params(),
        "min_turnover": MIN_TURNOVER,
        "top_share": TOP_SHARE,
        "big_move": BIG_MOVE,
        "target_forecast": TARGET_FORECAST,
        "working_days": [day for day in days if is_working_day(day)],
        "first": first,
        "last": last,
    }


def _numeric(value: float) -> Decimal:
    """A float8 as Postgres casts it to numeric: 15 significant digits (DBL_DIG)."""
    return Decimal(format(value, ".15g"))


class Outcome(NamedTuple):
    return_20: Decimal  # from the open of t+1
    move_20: Decimal  # from the close of t: hit10_20


class Label(NamedTuple):
    return_20: float
    percentile_20: float
    hit: bool  # top20_20
    hit10_20: bool


def outcome(
    sessions: list[dt.date], index: int, bars: Mapping[dt.date, Price], is_working_day: Callable[[dt.date], bool]
) -> Outcome | None:
    """The outcome of one symbol decided on `sessions[index]`, or None where `_FILL` leaves it out.

    `sessions` is every distinct date of `vn_stock_prices` (all symbols), ascending; `bars` the symbol's rows by date.
    Same rules as `_FILL`: a bar on t and on each of the HORIZON sessions after it, no one-day change beyond the
    band (`band.max_move`, in float, as the SQL), HORIZON working days in (t, t+HORIZON]; the returns in numeric.
    """
    window = sessions[index : index + HORIZON + 1]
    if len(window) <= HORIZON or any(day not in bars for day in window):
        return None
    if any(
        abs(bars[after].close / bars[before].close - 1) > band.max_move(bars[after].symbol, after)
        for before, after in pairwise(window)
    ):
        return None
    start, end = window[0], window[-1]
    if sum(is_working_day(start + dt.timedelta(days=n)) for n in range(1, (end - start).days + 1)) != HORIZON:
        return None
    finish = _numeric(bars[end].close)
    return Outcome(finish / _numeric(bars[window[1]].open) - 1, finish / _numeric(bars[start].close) - 1)


def rank(outcomes: Mapping[str, Outcome]) -> dict[str, Label]:
    """The labels of one session from the outcomes of its universe (the symbols with one), as `_FILL` ranks them."""
    returns = sorted(known.return_20 for known in outcomes.values())
    others = len(returns) - 1
    labels = {}
    for symbol, known in outcomes.items():
        below = sum(value < known.return_20 for value in returns)
        labels[symbol] = Label(
            return_20=float(known.return_20),
            percentile_20=below / others if others else 0.0,
            hit=below > (1 - TOP_SHARE) * others or known.return_20 >= BIG_MOVE,
            hit10_20=known.move_20 >= TARGET_FORECAST,
        )
    return labels
