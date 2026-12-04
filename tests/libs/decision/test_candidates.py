import datetime as dt
from pathlib import Path

import pytest

from libs.decision import panel
from libs.decision.candidates import (
    BARS,
    MIN_SCORE,
    SETUP,
    WEEKS,
    Bar,
    DecisionInput,
    build_input,
    entry_setup,
    read_input,
    score_trend,
    setup_inputs,
    weekday,
    weekly_bars,
    write_input,
)
from libs.indicators import Series, TalibIndicators, Values
from tests.libs.analysis.fakes import make_rows
from tests.libs.decision.fakes import DAY, report, result, write_history

MONDAY = dt.date(2026, 11, 2)


def symbols(data: DecisionInput) -> list[str]:
    return [candidate.symbol for candidate in data.symbols]


def test_keeps_the_symbols_from_the_minimum_score_up_in_the_reports_order(tmp_path: Path) -> None:
    """Exactly the minimum is in, just under it is out, and so is a symbol without a score (insufficient data)."""
    assert MIN_SCORE == 30
    rows = [("FPT", 85), ("HPG", MIN_SCORE), ("AAM", 29.9), ("VCB", None), ("SSI", 61.5)]
    for code, _ in rows:
        write_history(tmp_path, code)
    data = build_input(report(*(result(code, score) for code, score in rows)), tmp_path)
    assert data.session == DAY
    assert symbols(data) == ["FPT", "HPG", "SSI"]
    assert data.symbols[0].score == 85
    assert data.symbols[0].indicators[0].raw == {"close_vs_sma20": 0.02}


def test_gives_each_candidate_its_last_bars_ascending_without_the_source_columns(tmp_path: Path) -> None:
    write_history(tmp_path, "HPG", count=BARS + 10)
    bars = build_input(report(result("HPG", 70)), tmp_path).symbols[0].bars
    assert len(bars) == BARS
    assert [bar.date for bar in bars] == sorted(bar.date for bar in bars)
    assert bars[-1].date == DAY
    assert set(bars[0].model_dump()) == {"date", "open", "high", "low", "close", "volume"}


def test_never_gives_a_bar_after_the_session(tmp_path: Path) -> None:
    """A history that runs on past the session (a sync stored newer bars) is cut at it."""
    write_history(tmp_path, "HPG", count=70, end=DAY + dt.timedelta(days=3))
    bars = build_input(report(result("HPG", 70)), tmp_path).symbols[0].bars
    assert bars[-1].date == DAY
    assert len(bars) == BARS


def test_a_short_history_gives_all_its_bars(tmp_path: Path) -> None:
    write_history(tmp_path, "HPG", count=10)
    assert len(build_input(report(result("HPG", 70)), tmp_path).symbols[0].bars) == 10


def test_a_candidate_without_a_history_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_input(report(result("HPG", 70)), tmp_path)


def test_nobody_at_the_minimum_gives_an_empty_list(tmp_path: Path) -> None:
    data = build_input(report(result("AAM", 12), result("VCB", None)), tmp_path)
    assert (data.session, data.symbols) == (DAY, [])


def test_the_file_round_trips(tmp_path: Path) -> None:
    write_history(tmp_path, "HPG")
    data = build_input(report(result("HPG", 70)), tmp_path)
    path = tmp_path / "out" / "input.json"
    write_input(data, path)
    assert read_input(path) == data


def weekdays(first: dt.date, last: dt.date) -> list[Bar]:
    """A bar on every weekday from `first` to `last`, close = the day of the month, volume 100."""
    days = [first + dt.timedelta(days=n) for n in range((last - first).days + 1)]
    return [
        Bar(date=d, open=d.day - 0.5, high=d.day + 1, low=d.day - 1, close=d.day, volume=100)
        for d in days
        if d.weekday() < 5
    ]


def test_weekly_bars_leave_out_the_week_of_the_session_until_its_friday() -> None:
    """Two full weeks, then a Wednesday: the third week is not completed yet. On its Friday it is."""
    wednesday = weekly_bars(weekdays(MONDAY, MONDAY + dt.timedelta(days=16)))
    assert [week.date for week in wednesday] == [dt.date(2026, 11, 6), dt.date(2026, 11, 13)]
    friday = weekly_bars(weekdays(MONDAY, MONDAY + dt.timedelta(days=18)))
    assert [week.date for week in friday] == [dt.date(2026, 11, 6), dt.date(2026, 11, 13), dt.date(2026, 11, 20)]
    week = {"date": dt.date(2026, 11, 13), "open": 8.5, "high": 14, "low": 8, "close": 13, "volume": 500}
    assert friday[1].model_dump() == week


def test_weekly_bars_close_a_week_on_its_last_working_day() -> None:
    """Friday 2026-11-20 off: Thursday the 19th is the week's last session, so the week is whole on it."""
    thursday = weekdays(MONDAY, MONDAY + dt.timedelta(days=17))
    assert [week.date for week in weekly_bars(thursday)][-1] == dt.date(2026, 11, 13)  # Monday to Friday
    off_friday = weekly_bars(thursday, lambda day: day.weekday() < 5 and day != dt.date(2026, 11, 20))
    assert [week.date for week in off_friday][-1] == dt.date(2026, 11, 19)


def test_weekly_bars_leave_out_a_first_week_cut_by_the_window() -> None:
    """A window that starts on a Wednesday: its first week has working days before it, so it is not a whole week."""
    wednesday = weekly_bars(weekdays(MONDAY + dt.timedelta(days=2), MONDAY + dt.timedelta(days=18)))
    assert [week.date for week in wednesday] == [dt.date(2026, 11, 13), dt.date(2026, 11, 20)]
    holiday = weekly_bars(  # the Monday and Tuesday off: the week starts on Wednesday and is whole
        weekdays(MONDAY + dt.timedelta(days=2), MONDAY + dt.timedelta(days=18)),
        lambda day: day.weekday() < 5 and day not in (MONDAY, MONDAY + dt.timedelta(days=1)),
    )
    assert holiday[0].date == dt.date(2026, 11, 6)


def test_weekly_bars_of_nothing() -> None:
    assert weekly_bars([]) == []


class Macd(TalibIndicators):
    """TA-Lib, except a MACD line and signal the test chooses: `daily` for the daily series, `weekly` for the weekly."""

    def __init__(self, daily: tuple[Series, Series], weekly: tuple[Series, Series]) -> None:
        self.daily, self.weekly = daily, weekly

    def macd(self, values: Values, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
        line, signal_line = self.daily if len(values) > 100 else self.weekly
        line, signal_line = line[-len(values) :], signal_line[-len(values) :]
        histogram = [None if a is None or b is None else a - b for a, b in zip(line, signal_line, strict=True)]
        return line, signal_line, histogram


def test_setup_inputs_read_the_last_cross_and_the_weekly_macd() -> None:
    """Daily: below the signal, then above it from the session before t; weekly: the histogram -0.5 then -0.2."""
    daily = weekdays(dt.date(2025, 12, 1), dt.date(2026, 11, 20))  # 255 weekdays, the last a Friday; close = day
    n = len(daily)
    gaps = [None] * 33 + [-1.0] * (n - 35) + [0.2, 0.3]
    weeks = len(weekly_bars(daily))
    w_line = [-2.0] * weeks
    w_hist = [None] * 33 + [-0.5] * (weeks - 34) + [-0.2]
    engine = Macd(
        ([0.0] * n, [None if g is None else -g for g in gaps]),
        (w_line, [None if h is None else -2.0 - h for h in w_hist]),
    )
    values = setup_inputs(daily, engine)
    assert set(values) == set(SETUP)
    assert values["macd_minus_signal"] == pytest.approx(0.3 / 20)  # the close of 2026-11-20 is 20
    assert values["sessions_since_macd_cross"] == 1
    assert values["w_macd"] == pytest.approx(-2.0 / 20)
    assert values["w_macd_hist"] == pytest.approx(-0.2 / 20)
    assert values["w_macd_hist_change"] == pytest.approx(0.3 / 20)
    assert values["w_close_location"] == pytest.approx((20 - 15) / (21 - 15))  # the week of 16 to 20 November
    assert values["w_volume_ratio"] == pytest.approx(1.0)
    assert values["w_rsi14"] is not None
    assert entry_setup(values)


def test_setup_inputs_of_a_short_window_are_empty_where_a_window_is_not_full() -> None:
    values = setup_inputs(weekdays(MONDAY, MONDAY + dt.timedelta(days=30)), TalibIndicators())
    assert values == dict.fromkeys(SETUP) | {"w_close_location": values["w_close_location"]}
    assert setup_inputs([], TalibIndicators()) == dict.fromkeys(SETUP)


SETUP_MET = {
    "macd_minus_signal": 0.01,
    "sessions_since_macd_cross": 0,
    "w_macd": -0.02,
    "w_macd_hist": 0.0,
    "w_macd_hist_change": 0.001,
    "w_rsi14": 40.0,
    "w_close_location": 0.5,
    "w_volume_ratio": 1.0,
}


def test_the_entry_setup_at_its_bounds() -> None:
    """A cross 2 sessions before t still counts, a weekly histogram of exactly 0 too."""
    assert entry_setup(SETUP_MET)
    assert entry_setup(SETUP_MET | {"sessions_since_macd_cross": 2})


@pytest.mark.parametrize(
    "change",
    [
        {"sessions_since_macd_cross": 3},  # crossed too long ago
        {"sessions_since_macd_cross": None},  # no cross in the window: known, not met
        {"macd_minus_signal": 0.0},  # back under its signal
        {"w_macd": 0.0},  # the weekly MACD is not low
        {"w_macd_hist": 0.001},  # the weekly histogram already positive
        {"w_macd_hist_change": 0.0},  # not turning up
    ],
)
def test_the_entry_setup_fails_on_any_leg(change: dict) -> None:
    assert entry_setup(SETUP_MET | change) is False


@pytest.mark.parametrize("name", ["macd_minus_signal", "w_macd", "w_macd_hist", "w_macd_hist_change"])
def test_the_entry_setup_is_unknown_without_a_macd_value(name: str) -> None:
    """A short history, not a setup that failed: the tabular models see it missing, not 0."""
    assert entry_setup(SETUP_MET | {name: None}) is None


def test_the_setup_of_a_candidate_equals_the_panels() -> None:
    """The same rows as stored prices (the panel) and as history bars (the candidates) give the same values."""
    rows = make_rows("HPG", 260, daily_growth=1.001)
    bars = [Bar.model_validate(row.model_dump(include=set(Bar.model_fields))) for row in rows]
    from_panel = panel.setup_row(rows, TalibIndicators(), weekday)
    assert from_panel == {**setup_inputs(bars, TalibIndicators()), "entry_setup": int(entry_setup(from_panel))}
    assert from_panel["w_macd"] is not None and from_panel["w_volume_ratio"] is not None


def test_score_trend_of_a_rising_score() -> None:
    trend = score_trend([40.0 + n for n in range(20)])
    assert (trend.change_5, trend.change_20, trend.trend) == (5, 19, "rising")
    assert trend.slope_20 == pytest.approx(1.0)


def test_score_trend_of_a_falling_and_a_flat_score() -> None:
    assert score_trend([60.0 - n for n in range(20)]).trend == "falling"
    flat = score_trend([None] * 8 + [50.0, 51.0] * 6)  # 12 known: enough for a slope
    assert flat.trend == "flat" and flat.change_20 is None and flat.change_5 == 1


def test_score_trend_needs_enough_known_scores() -> None:
    trend = score_trend([None] * 11 + [40.0 + n for n in range(9)])
    assert (trend.slope_20, trend.trend) == (None, None)
    assert trend.change_5 == 5


def test_a_candidate_carries_its_weeks_setup_and_scores(tmp_path: Path) -> None:
    write_history(tmp_path, "HPG", count=300)
    write_history(tmp_path, "FPT", count=300)
    scores = {"HPG": [40.0 + n for n in range(20)]}  # the last, 59, replayed: the report's 70 replaces it
    hpg, fpt = build_input(report(result("HPG", 70), result("FPT", 60)), tmp_path, scores).symbols
    # the last 260 rows only (SETUP_SESSIONS), one a calendar day here: 37 weeks less the first, cut mid-week (260
    # sessions hold 52)
    assert len(hpg.weekly_bars) == 36 <= WEEKS
    assert hpg.weekly_bars[-1].date < DAY  # DAY is a Tuesday: its week is not completed
    assert set(hpg.setup) == set(SETUP)
    assert hpg.entry_setup == entry_setup(hpg.setup)
    assert (hpg.scores, hpg.score_trend.trend) == ([*scores["HPG"][:-1], 70], "rising")
    assert (fpt.scores, fpt.score_trend.trend) == ([None] * 19 + [60], None)  # no score history known
