"""The day's candidates: the symbols the deciders answer for (Phase 2). Plain pydantic models and files.

The filter job (`scripts/vn_stock_decision_filter.py`) builds `DecisionInput` from the analysis of the day, the price
history of the same run and the score history replayed from the stored prices (`panel.score_history`), writes it as one
JSON file, and the decide and notify jobs read it back.

The entry setup of Phase 6 step 2 (docs/plans/phase-6-20-session-horizon.md) is computed here, on the last
`SETUP_SESSIONS` bars up to the session, for the candidates and for the panel alike: MACD and RSI are recursive, so
another window would give other values.
"""

import datetime as dt
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal, Protocol

from libs.analysis.features import mean
from libs.analysis.models import AnalysisReport, Model, SymbolResult
from libs.indicators import Indicators, TalibIndicators

# a symbol is a candidate from this score (inclusive) up, the same for every decider: 40 until the scoring table of
# 2026-12-03, whose score gives about half to a fifth of the candidates at 40 (user, 2026-12-04)
MIN_SCORE = 30
BARS = 60  # the last sessions of price history given to a decider with each symbol
# The setup's window and the weekly bars' source: the 260 of `HISTORY_SESSIONS` until 2026-12-03, kept when the
# history grew to 360 for the monthly RSI of the score, so the setup's values did not move
SETUP_SESSIONS = 260
WEEKS = 52  # the last completed weeks given beside them (260 sessions hold about 52)
# The daily MACD crossed above its signal on t, t-1 or t-2: the exploration's "within 2 sessions" (plan, "Decisions"),
# whose 4.6 daily crosses a session this count reproduces (`< 2` gives 3.1)
CROSS_SESSIONS = 2
VOLUME_WEEKS = 10  # `w_volume_ratio`: last week's volume against the average of the weeks before
SETUP = (
    "macd_minus_signal",
    "sessions_since_macd_cross",
    "w_macd",
    "w_macd_hist",
    "w_macd_hist_change",
    "w_rsi14",
    "w_close_location",
    "w_volume_ratio",
)
SCORE_SESSIONS = 20  # the score history given to the LLM and Jev
MIN_SCORES = 10  # known scores needed for a slope
TREND_SLOPE = 0.5  # score points per session: `rising` from +0.5 (+10 over 20 sessions), `falling` from -0.5


class Bar(Model):
    """One daily bar, prices in thousand VND."""

    date: dt.date
    open: float
    high: float
    low: float
    close: float
    volume: int


WorkingDay = Callable[[dt.date], bool]


def weekday(day: dt.date) -> bool:
    """The default calendar: Monday to Friday. The jobs pass the market's (`scripts.vn_holiday.off_reason`)."""
    return day.weekday() < 5


class Ohlcv(Protocol):
    """A daily bar: a `Bar` or a stored `Price` row."""

    date: dt.date
    open: float
    high: float
    low: float
    close: float
    volume: int


class ScoreTrend(Model):
    """How the score moved over the last SCORE_SESSIONS sessions; None where too few scores are known."""

    change_5: float | None  # the score on the session minus the score 5 sessions before
    change_20: float | None  # the score on the session minus the first of the SCORE_SESSIONS
    slope_20: float | None  # least-squares slope through the known scores, points per session
    trend: Literal["rising", "flat", "falling"] | None  # from slope_20 and TREND_SLOPE


class Candidate(SymbolResult):
    """A symbol of the analysis with its recent bars, ascending by date, the last one on or before the session; its
    completed weeks; its entry setup; its score over the last sessions, oldest first, the last on the session (None
    where the symbol was outside that session's universe)."""

    bars: list[Bar]
    weekly_bars: list[Bar]
    setup: dict[str, float | None]
    entry_setup: bool | None
    scores: list[float | None]
    score_trend: ScoreTrend


class DecisionInput(Model):
    """The file the filter job writes: the session decided and its candidates, in the report's ranking order."""

    session: dt.date
    symbols: list[Candidate]


def read_bars(path: Path) -> list[Bar]:
    """The rows of one `<SYMBOL>.json` of the history (what `vn_stock_get_history` wrote), as bars."""
    return [Bar.model_validate(_bar_fields(row)) for row in json.loads(path.read_text(encoding="utf-8"))]


def _bar_fields(row: dict) -> dict:
    """A history row also has `symbol`, `source` and `unit`, which a bar does not keep."""
    return {key: row[key] for key in Bar.model_fields}


def _other_working_day(day: dt.date, step: int, is_working_day: WorkingDay) -> bool:
    """Whether `day`'s ISO week has a working day after it (`step` 1) or before it (`step` -1)."""
    week = day.isocalendar()[:2]
    day += dt.timedelta(days=step)
    while day.isocalendar()[:2] == week:
        if is_working_day(day):
            return True
        day += dt.timedelta(days=step)
    return False


def weekly_bars(daily: Sequence[Ohlcv], is_working_day: WorkingDay = weekday) -> list[Bar]:
    """The whole weeks (ISO weeks) of `daily`, each dated by its last session. The week of the last bar (the session t)
    is left out while a working day of it is still to come, so the Thursday before a holiday Friday completes its week;
    the first week is left out when it has a working day before the window's first bar (the window starts mid-week, or
    the symbol was listed mid-week)."""
    weeks: dict[tuple[int, int], list[Ohlcv]] = {}
    for bar in daily:
        weeks.setdefault(bar.date.isocalendar()[:2], []).append(bar)
    if daily and _other_working_day(daily[-1].date, 1, is_working_day):
        weeks.pop(daily[-1].date.isocalendar()[:2])
    if daily and _other_working_day(daily[0].date, -1, is_working_day):
        weeks.pop(daily[0].date.isocalendar()[:2], None)
    return [
        Bar(
            date=week[-1].date,
            open=week[0].open,
            high=max(bar.high for bar in week),
            low=min(bar.low for bar in week),
            close=week[-1].close,
            volume=sum(bar.volume for bar in week),
        )
        for week in weeks.values()
    ]


def setup_inputs(
    daily: Sequence[Ohlcv], engine: Indicators, is_working_day: WorkingDay = weekday
) -> dict[str, float | None]:
    """The SETUP values on the last SETUP_SESSIONS bars of `daily` (up to t): MACD (12, 26, 9) values as a fraction
    of the close, so they compare across symbols; a value is None until its window is full."""
    daily = daily[-SETUP_SESSIONS:]
    out: dict[str, float | None] = dict.fromkeys(SETUP)
    closes = [bar.close for bar in daily]
    line, signal, _ = engine.macd(closes)
    gaps = [None if a is None or b is None else a - b for a, b in zip(line, signal, strict=True)]
    if gaps and gaps[-1] is not None:
        out["macd_minus_signal"] = gaps[-1] / closes[-1]
    for age in range(len(gaps) - 1):  # the last cross above: above on t-age, not above the session before
        now, before = gaps[-1 - age], gaps[-2 - age]
        if now is None or before is None:
            break
        if now > 0 >= before:
            out["sessions_since_macd_cross"] = age
            break
    weeks = weekly_bars(daily, is_working_day)
    if not weeks:
        return out
    week = weeks[-1]
    w_closes = [bar.close for bar in weeks]
    w_line, _, w_hist = engine.macd(w_closes)
    if w_line[-1] is not None and w_hist[-1] is not None:
        out["w_macd"] = w_line[-1] / week.close
        out["w_macd_hist"] = w_hist[-1] / week.close
        if len(w_hist) > 1 and w_hist[-2] is not None:
            out["w_macd_hist_change"] = (w_hist[-1] - w_hist[-2]) / week.close
    out["w_rsi14"] = engine.rsi(w_closes, 14)[-1]
    if week.high > week.low:
        out["w_close_location"] = (week.close - week.low) / (week.high - week.low)
    before = [bar.volume for bar in weeks[-1 - VOLUME_WEEKS : -1]]
    if len(before) == VOLUME_WEEKS and mean(before) > 0:
        out["w_volume_ratio"] = week.volume / mean(before)
    return out


def entry_setup(setup: dict[str, float | None]) -> bool | None:
    """The plan's rule: the daily MACD crossed above its signal at most CROSS_SESSIONS sessions ago and is still above
    it; the weekly MACD line is below 0 and its histogram at most 0 and higher than the week before. None when a MACD
    value it reads is not known yet (a short history); no cross in the window is known, and fails it."""
    age, gap = setup["sessions_since_macd_cross"], setup["macd_minus_signal"]
    w_macd, w_hist, w_change = setup["w_macd"], setup["w_macd_hist"], setup["w_macd_hist_change"]
    if gap is None or w_macd is None or w_hist is None or w_change is None:
        return None
    return age is not None and age <= CROSS_SESSIONS and gap > 0 and w_macd < 0 and w_hist <= 0 < w_change


def score_trend(scores: list[float | None]) -> ScoreTrend:
    """`scores`: the last SCORE_SESSIONS sessions' scores, oldest first, the last on the session."""

    def change(sessions: int) -> float | None:
        if len(scores) < sessions or scores[-1] is None or scores[-sessions] is None:
            return None
        return scores[-1] - scores[-sessions]  # type: ignore[operator]

    known = [(index, score) for index, score in enumerate(scores) if score is not None]
    slope = trend = None
    if len(known) >= MIN_SCORES:
        x_mean = mean([index for index, _ in known])
        y_mean = mean([score for _, score in known])
        slope = sum((i - x_mean) * (y - y_mean) for i, y in known) / sum((i - x_mean) ** 2 for i, _ in known)
        trend = "rising" if slope >= TREND_SLOPE else "falling" if slope <= -TREND_SLOPE else "flat"
    return ScoreTrend(change_5=change(6), change_20=change(SCORE_SESSIONS), slope_20=slope, trend=trend)


def build_input(
    report: AnalysisReport,
    history_dir: Path,
    scores: dict[str, list[float | None]] | None = None,
    *,
    min_score: float = MIN_SCORE,
    bars: int = BARS,
    engine: Indicators | None = None,
    is_working_day: WorkingDay = weekday,
) -> DecisionInput:
    """The symbols of `report` scored `min_score` or more, in the report's order, each with its last `bars` bars up to
    the session (`report.as_of`), never after, its last WEEKS completed weeks and its setup (both from the last
    SETUP_SESSIONS bars), and its score history from `scores` (symbol -> SCORE_SESSIONS scores, the last on the
    session; a symbol missing from it has none known), whose last one is replaced by the report's own score, the one
    the candidate shows. A symbol without a score (insufficient data) is never a candidate. Every candidate must have
    its history file: the analysis was computed from the same directory."""
    engine = engine or TalibIndicators()
    candidates = []
    for result in report.symbols:
        if result.score is None or result.score < min_score:
            continue
        history = [bar for bar in read_bars(history_dir / f"{result.symbol}.json") if bar.date <= report.as_of]
        window = history[-SETUP_SESSIONS:]
        setup = setup_inputs(window, engine, is_working_day)
        known = (scores or {}).get(result.symbol, [None] * SCORE_SESSIONS)
        history_scores = [*known[:-1], result.score]
        candidates.append(
            Candidate(
                **result.model_dump(),
                bars=history[-bars:],
                weekly_bars=weekly_bars(window, is_working_day)[-WEEKS:],
                setup=setup,
                entry_setup=entry_setup(setup),
                scores=history_scores,
                score_trend=score_trend(history_scores),
            )
        )
    return DecisionInput(session=report.as_of, symbols=candidates)


def write_input(data: DecisionInput, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data.model_dump_json(indent=1), encoding="utf-8")


def read_input(path: Path) -> DecisionInput:
    return DecisionInput.model_validate_json(path.read_text(encoding="utf-8"))
