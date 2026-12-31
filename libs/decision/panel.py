"""The feature panel of Phase 3 (docs/plans/phase-3-logistic-regression-score.md, step 1), also TabICL's context.

Replays the live run on every past session t the screen would have screened (a working day, `MIN_COVERAGE` of the
previous stored session's symbols with a bar on t): the screen's universe (`MIN_TURNOVER` over `TURNOVER_SESSIONS`
rows, a traded bar on t), then the scoring of `libs/analysis` on each symbol's last `HISTORY_SESSIONS` bars up to t,
the same window `vn_stock_get_history` gives the live run (RSI and PPO are recursive, so a longer window would change
them).
One row per (date, symbol): the 21 raw inputs (`INPUTS`), step 4's 14 inputs from the bars (`EXTRA`), Phase 6's entry
setup (`SETUP`: 8 values and the `entry_setup` flag as 0 or 1, `libs/decision/candidates.py`), the 0-100 `score` and the
forward labels of `libs/decision/outcome.py`.
Main dependencies only (CI's test job installs only `dev`): plain dicts, no pandas.
"""

import datetime as dt
import json
import math
from bisect import bisect_right
from collections.abc import Callable, Collection
from statistics import median

from sqlalchemy import Engine
from sqlmodel import Session, select

from libs.analysis import scoring
from libs.analysis.features import Candles, Detection, mean
from libs.analysis.gates import CEILING_TOLERANCE
from libs.analysis.models import IndicatorResult
from libs.analysis.report import symbol_result
from libs.constants import HISTORY_SESSIONS, MIN_COVERAGE, MIN_TURNOVER, TURNOVER_SESSIONS
from libs.db.models import Price, Ranking
from libs.decision import band, candidates
from libs.decision.outcome import outcome, rank
from libs.indicators import Indicators

# Option B: #5 needs 200 rows (#17, 250 rows, was dropped from the table on 2026-12-03); #19 is #1's raw value again.
# #26 (monthly RSI, about 330 rows) is kept (user, 2026-12-03): prod stores prices from 2019, so it is known on the
# panel's rows
DROPPED = (5, 19)
INPUTS = {indicator.id: indicator.raw_name for indicator in scoring.INDICATORS if indicator.id not in DROPPED}
# Step 4's inputs, straight from the bars (definitions in the plan, step 4). INPUTS was the 21 of step 3 until the
# table of 2026-12-03, which made it 21 (#4, #6, #7 out; #25, #26, #27 in)
EXTRA = (
    "return_1",
    "return_5",
    "log_turnover",
    "amihud",
    "limit_up_days",
    "limit_down_days",
    "dist_to_ceiling",
    "gap",
    "range_pct",
    "upper_shadow",
    "lower_shadow",
    "max_return_20",
    "drawdown_60",
    "volume_change_1",
)
SETUP = (*candidates.SETUP, "entry_setup")  # Phase 6 step 2, apart from EXTRA: `research/` pins the 14
EXTRA_SESSIONS, DRAWDOWN_SESSIONS = 20, 60
SCORE_MARGIN = 10  # `score_history`: stored sessions read beyond the 20, to make up for the ones `screen` refuses
LABELS = ("fwd_return_20", "excess_return_20", "beat_median", "top20_20")  # `outcome.rank`: return_20 and hit
UP_DAY_SINCE = "up_day"  # #12 stores this key since #33 (2026-11-16); older rows hold the gated value instead
REL_TOL, ABS_TOL = 1e-6, 1e-9  # the windows are the same, so only float noise is allowed

WARM_UP = 70  # sessions: the most rows any of the 21 inputs needs (#9, #11, #24); the panel starts on the 70th
# The backfill of every symbol starts here. Older bars are only the whole histories `vn_stock_dividend_history`
# re-stores from 2019 for a symbol going ex-rights (3 symbols on 2026-11-28): a session of those few is no universe.
BACKFILL_START = dt.date(2025, 1, 2)

Prices = dict[str, list[Price]]  # symbol -> every stored row, ascending by date
Replayed = dict[str, tuple[dict[int, scoring.Raw], list[IndicatorResult], float, float | None]]


def load_prices(engine: Engine) -> Prices:
    """Every row of `vn_stock_prices` (about 170,000), grouped by symbol."""
    prices: Prices = {}
    with Session(engine) as session:
        for row in session.exec(select(Price).order_by(Price.symbol, Price.date)):
            prices.setdefault(row.symbol, []).append(row)
    return prices


def _window(rows: list[Price], dates: list[dt.date], t: dt.date) -> list[Price]:
    """The last HISTORY_SESSIONS rows up to t, as `vn_stock_get_history.get_history` reads them."""
    end = bisect_right(dates, t)
    return rows[max(0, end - HISTORY_SESSIONS) : end]


def replay(prices: Prices, dates: dict[str, list[dt.date]], t: dt.date, engine: Indicators) -> Replayed:
    """What the live run would have scored on t: per symbol of the universe, its raw values, its indicator results (the
    stored `indicators`), its turnover and its score."""
    history = {}
    for symbol, rows in prices.items():
        window = _window(rows, dates[symbol], t)
        recent = window[-TURNOVER_SESSIONS:]
        if window and window[-1].date == t and window[-1].volume > 0:  # traded on t
            if mean([row.close * row.volume for row in recent]) >= MIN_TURNOVER:
                history[symbol] = Candles.from_prices(window)
    raws = {symbol: scoring.raw_values(candles, engine) for symbol, candles in history.items()}
    ranks = scoring.percentile_ranks(raws)
    result = {}
    for symbol, candles in history.items():
        indicators = scoring.score_indicators(raws[symbol], ranks[symbol])
        scored = symbol_result(symbol, candles, indicators, dt.date.min, t)  # the listing date only sets a flag
        result[symbol] = (raws[symbol], indicators, scored.turnover, scored.score)
    return result


def _input(raw: scoring.Raw, name: str) -> float | None:
    """The raw value as a number. A shape (#22-#24) gives its strength (it was the input even while the uptrend gate,
    dropped on 2026-12-03, blocked the points of #22 and #23); #12 gives the real volume ratio (its detail of that
    name), not the strength gated on up days."""
    return float(raw.details.get(name, raw.strength)) if isinstance(raw, Detection) else raw  # type: ignore[arg-type]


def extra_inputs(bars: list[Price]) -> dict[str, float | None]:
    """Step 4's 14 inputs on the window up to t (`bars[-1]` is t). A day whose one-day change is beyond the band
    (`band.max_move`) is an ex-rights date on adjusted prices: skipped in the 20-session counts, and the one-day inputs
    of such a t are None."""
    out: dict[str, float | None] = dict.fromkeys(EXTRA)
    last = bars[-1]
    out["log_turnover"] = math.log(mean([bar.close * bar.volume for bar in bars[-TURNOVER_SESSIONS:]]))
    out["range_pct"] = (last.high - last.low) / last.close
    out["upper_shadow"] = (last.high - max(last.open, last.close)) / last.close
    out["lower_shadow"] = (min(last.open, last.close) - last.low) / last.close
    if len(bars) >= DRAWDOWN_SESSIONS:
        out["drawdown_60"] = last.close / max(bar.close for bar in bars[-DRAWDOWN_SESSIONS:]) - 1
    if len(bars) < 2:
        return out
    previous = bars[-2]
    changes = [bar.close / before.close - 1 for before, bar in zip(bars, bars[1:], strict=False)]
    if abs(changes[-1]) <= band.max_move(last.symbol, last.date):
        out["return_1"] = changes[-1]
        out["gap"] = last.open / previous.close - 1
        out["dist_to_ceiling"] = previous.close * (1 + band.ceiling(last.symbol, last.date)) / last.close - 1
    if previous.volume > 0:
        out["volume_change_1"] = math.log(last.volume / previous.volume)
    if len(bars) > 5:
        out["return_5"] = last.close / bars[-6].close - 1
    if len(changes) >= EXTRA_SESSIONS:
        recent = changes[-EXTRA_SESSIONS:]
        days = bars[-EXTRA_SESSIONS:]
        kept = [  # with the band of its day
            (change, band.ceiling(bar.symbol, bar.date))
            for change, bar in zip(recent, days, strict=True)
            if abs(change) <= band.max_move(bar.symbol, bar.date)
        ]
        # a ceiling (floor) close, as `gates.flags` tells one
        out["limit_up_days"] = sum(change >= (1 + limit) * (1 - CEILING_TOLERANCE) - 1 for change, limit in kept)
        out["limit_down_days"] = sum(change <= (1 - limit) * (1 + CEILING_TOLERANCE) - 1 for change, limit in kept)
        out["max_return_20"] = max((change for change, _ in kept), default=None)
        pairs = zip(recent, days, strict=True)
        ratios = [abs(change) / (bar.close * bar.volume) for change, bar in pairs if bar.volume]
        illiquidity = mean(ratios) if ratios else 0.0
        out["amihud"] = math.log(illiquidity) if illiquidity > 0 else None
    return out


def setup_row(
    bars: list[Price], engine: Indicators, is_working_day: Callable[[dt.date], bool]
) -> dict[str, float | None]:
    """The SETUP columns on the window up to t, as the candidates get them; `entry_setup` 0 or 1, None when unknown."""
    values = candidates.setup_inputs(bars, engine, is_working_day)
    flag = candidates.entry_setup(values)
    return {**values, "entry_setup": None if flag is None else int(flag)}


def build_panel(
    prices: Prices, start: dt.date, end: dt.date, is_working_day: Callable[[dt.date], bool], indicators: Indicators
) -> list[dict]:
    """One row per (date, symbol) of the universe, for every stored session in [start, end] that `screen` would accept
    (a working day, not a partial sync). A cell is None when it cannot be computed; the labels are None until t+20 is
    stored (and wherever `outcome` leaves them empty). A skipped session still counts in t+20, as in `_FILL`.
    `prices`: what `load_prices` returned."""
    dates = {symbol: [row.date for row in rows] for symbol, rows in prices.items()}
    by_date = {symbol: {row.date: row for row in rows} for symbol, rows in prices.items()}
    sessions = sorted({day for days in dates.values() for day in days})
    panel = []
    for index, t in enumerate(sessions):
        if not start <= t <= end or not is_working_day(t):
            continue
        before = [bars for bars in by_date.values() if index and sessions[index - 1] in bars]
        if sum(t in bars for bars in before) < MIN_COVERAGE * len(before):  # a partial sync, which `screen` refuses
            continue
        rows = []
        universe = replay(prices, dates, t, indicators)
        outcomes = {symbol: outcome(sessions, index, by_date[symbol], is_working_day) for symbol in universe}
        labels = rank({symbol: known for symbol, known in outcomes.items() if known is not None})
        for symbol, (raws, _, turnover, score) in universe.items():
            labelled = labels.get(symbol)
            window = _window(prices[symbol], dates[symbol], t)
            rows.append(
                {
                    "date": t,
                    "symbol": symbol,
                    "turnover": turnover,
                    **{name: _input(raws[id_], name) for id_, name in INPUTS.items()},
                    **extra_inputs(window),
                    **setup_row(window, indicators, is_working_day),
                    "score": score,
                    "fwd_return_20": None if labelled is None else labelled.return_20,
                    "top20_20": None if labelled is None else int(labelled.hit),
                }
            )
        known = [row["fwd_return_20"] for row in rows if row["fwd_return_20"] is not None]
        middle = median(known) if known else None
        for row in rows:
            forward = row["fwd_return_20"]
            row["excess_return_20"] = None if forward is None else forward - middle
            row["beat_median"] = None if forward is None else int(forward > middle)
        panel.extend(rows)
    return panel


def score_history(
    prices: Prices, t: dt.date, is_working_day: Callable[[dt.date], bool], indicators: Indicators
) -> dict[str, list[float | None]]:
    """Each symbol's score on the last `candidates.SCORE_SESSIONS` sessions up to t, oldest first, the last on t, as
    the panel replays it (`vn_stock_rankings` keeps a score only for the scored symbols and only since 2026-11-11).
    The sessions before t are those `screen` would accept among the last SCORE_SESSIONS + SCORE_MARGIN stored ones,
    so a refused one (a partial sync) takes no slot; None where the symbol was outside that session's universe or
    unscored, and in the leading slots when too few sessions are accepted. Only the bars up to t are read."""
    prices = {symbol: [row for row in rows if row.date <= t] for symbol, rows in prices.items()}
    stored = sorted({row.date for rows in prices.values() for row in rows})
    if not stored:
        return {}
    rows = build_panel(prices, stored[-(candidates.SCORE_SESSIONS + SCORE_MARGIN) :][0], t, is_working_day, indicators)
    accepted = sorted({row["date"] for row in rows if row["date"] < t})[-(candidates.SCORE_SESSIONS - 1) :]
    sessions = [None] * (candidates.SCORE_SESSIONS - 1 - len(accepted)) + [*accepted, t]
    scores = {(row["date"], row["symbol"]): row["score"] for row in rows}
    symbols = {symbol for _, symbol in scores}
    return {symbol: [None if day is None else scores.get((day, symbol)) for day in sessions] for symbol in symbols}


def _expected(stored: dict, replayed: dict) -> dict:
    """The replayed facts in the stored form: a #12 row stored before #33 holds the gated strength (0 off up days)."""
    if "volume_vs_average" in stored and UP_DAY_SINCE not in stored and UP_DAY_SINCE in replayed:
        gated = replayed["volume_vs_average"] if replayed[UP_DAY_SINCE] else 0.0
        return {**{k: v for k, v in replayed.items() if k != UP_DAY_SINCE}, "volume_vs_average": gated}
    return replayed


def _same(stored: dict, expected: dict) -> bool:
    if stored.keys() != expected.keys():
        return False
    for key, value in stored.items():
        other = expected[key]
        if isinstance(value, int | float) and isinstance(other, int | float):
            if not math.isclose(value, other, rel_tol=REL_TOL, abs_tol=ABS_TOL):
                return False
        elif value != other:
            return False
    return True


def lookahead_check(
    engine: Engine, indicators: Indicators, prices: Prices, skip: Collection[dt.date] = ()
) -> tuple[int, list[str]]:
    """Replay every session of `vn_stock_rankings` and compare each stored indicator's `raw` with the replayed one.
    Returns (sessions compared, mismatches as readable lines). Zero sessions compared proves nothing. `prices`: what
    `load_prices` returned, to read the table once. `skip`: sessions whose differences are already explained (a stored
    bar changed after the live run), left out of the comparison and of the count. Only the rows scored with today's
    table (their stored `metadata` is today's `scoring.metadata()`) are compared: an older table has other indicators
    and other definitions (the table of 2026-12-03 dropped #4, #6, #7 and #17 and changed #3, #12, #16, #22 and #23),
    so its rows cannot be replayed today."""
    current = json.loads(json.dumps(scoring.metadata()))  # in its stored, JSON form
    with Session(engine) as session:
        query = select(Ranking.date, Ranking.symbol, Ranking.indicators).where(Ranking.meta == current)
        stored = session.exec(query.order_by(Ranking.date)).all()
    dates = {symbol: [row.date for row in rows] for symbol, rows in prices.items()}
    mismatches: list[str] = []
    by_session: dict[dt.date, list[tuple[str, list[dict]]]] = {}
    for day, symbol, items in stored:
        if day in skip:
            continue
        by_session.setdefault(day, []).append((symbol, items))
    for day, symbols in by_session.items():
        replayed = replay(prices, dates, day, indicators)
        for symbol, items in symbols:
            if symbol not in replayed:
                mismatches.append(f"{day} {symbol}: stored, but not in the replayed universe")
                continue
            again = {result.id: result.raw for result in replayed[symbol][1]}
            for item in items:
                expected = _expected(item["raw"], again[item["id"]])
                if not _same(item["raw"], expected):
                    mismatches.append(f"{day} {symbol} #{item['id']}: stored {item['raw']}, replayed {expected}")
    return len(by_session), mismatches
