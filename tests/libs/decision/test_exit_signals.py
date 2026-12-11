import datetime as dt
from typing import NamedTuple

import pytest

from libs.decision.exit_signals import NAMES, _weekly, exit_signals, signal_sale
from libs.decision.outcome import HORIZON
from libs.indicators import Series, Values
from tests.libs.analysis.fakes import StubIndicators

T = 30  # the call's session: 20 bars of volume average before t+1, and fewer than HISTORY_SESSIONS bars in all
MONDAY = dt.date(2026, 1, 5)


class Bar(NamedTuple):
    date: dt.date
    open: float
    high: float
    low: float
    close: float
    volume: int


def weekdays(n: int, start: dt.date = MONDAY) -> list[dt.date]:
    days, day = [], start
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day += dt.timedelta(days=1)
    return days


def quiet(n: int = T + HORIZON + 1, start: dt.date = MONDAY) -> list[Bar]:
    """Flat bars with no upper shadow: no signal fires on them."""
    return [Bar(day, 10.0, 10.0, 9.9, 10.0, 1000) for day in weekdays(n, start)]


def put(bars: list[Bar], d: int, **fields: float) -> None:
    bars[d] = bars[d]._replace(**fields)


class Engine(StubIndicators):
    """The stub with series chosen per test: `sma`, `macd` (line, signal), and `rsi` for the daily closes (`weekly` for
    a short series, the weekly closes)."""

    def __init__(
        self,
        sma: Series | None = None,
        macd: tuple[Series, Series] | None = None,
        rsi: Series | None = None,
        weekly: Series | None = None,
        patterns: dict[str, list[bool]] | None = None,
    ) -> None:
        super().__init__(0.0, None, patterns)
        self.sma_series, self.macd_series, self.daily, self.weekly = sma, macd, rsi, weekly

    def sma(self, values: Values, window: int) -> Series:
        return self.sma_series or [0.0] * len(values)

    def rsi(self, values: Values, window: int = 14) -> Series:
        if len(values) < T:  # the weekly closes
            return self.weekly or [50.0] * len(values)
        return self.daily or [50.0] * len(values)

    def macd(self, values: Values, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
        line, sig = self.macd_series or ([0.0] * len(values), [0.0] * len(values))
        return line, sig, [0.0] * len(values)


def fired(bars: list[Bar], engine: Engine | None = None, market: list[float | None] | None = None) -> dict:
    events = exit_signals(bars, T, engine or Engine(), market or [1.0] * len(bars))
    return {name: [k for k, on in enumerate(flags) if on] for name, flags in events.items() if any(flags)}


def test_quiet_bars_fire_nothing_and_hold() -> None:
    bars = quiet()
    assert fired(bars) == {}
    events = exit_signals(bars, T, Engine(), [None] * len(bars))
    assert signal_sale(bars, T, events).reason == "hold"


def test_a_needs_two_distribution_days_within_the_window_from_t_plus_1() -> None:
    bars = quiet()
    for d in (T, T + 3, T + 12):  # t does not count; t+12 is 9 sessions after t+3
        put(bars, d, close=bars[d - 1].close * 0.96, open=bars[d - 1].close, volume=3000)
        for n in range(d + 1, len(bars)):
            put(bars, n, open=bars[d].close, high=bars[d].close, low=bars[d].close * 0.99, close=bars[d].close)
    assert fired(bars)["A"] == [12]


def test_b_counts_red_candles_from_t_plus_1() -> None:
    bars = quiet()
    for d in (T - 1, T, T + 2, T + 3, T + 5, T + 6, T + 7, T + 9):
        put(bars, d, open=10.05)  # a red candle: close 10.0 under its open
    # from the sixth red one from t+1 (the two before t+1 do not count) until the window loses one
    assert fired(bars)["B"] == [9, 10, 11]


def test_c_is_a_cross_under_the_sma20_on_volume() -> None:
    bars = quiet()
    put(bars, T + 4, close=9.8, low=9.7, volume=2000)  # crosses under 9.9 on twice the volume
    put(bars, T + 5, close=9.7, low=9.6, volume=2000)  # still under: no new cross
    put(bars, T + 8, close=9.8, low=9.7, volume=1000)  # a cross without the volume
    sma = [9.9] * len(bars)
    assert fired(bars, Engine(sma=sma))["C"] == [4]


def test_d_fires_when_a_week_completes_with_a_low_under_the_two_weeks_before() -> None:
    bars = quiet()
    week_ends = [d for d in range(T + 1, len(bars)) if bars[d].date.weekday() == 4]
    lowest = week_ends[1] - 2  # the Wednesday of the second completed week after t
    put(bars, lowest, low=9.5)
    assert fired(bars)["D"] == [week_ends[1] - T]


def test_e_is_the_daily_or_the_weekly_rsi_above_70() -> None:
    bars = quiet(T + HORIZON + 1 + 50, MONDAY - dt.timedelta(weeks=10))  # 15 weeks or more before the hold
    t = T + 50
    daily = [50.0] * len(bars)
    daily[t + 4] = 75.0
    got = exit_signals(bars, t, Engine(rsi=daily), [1.0] * len(bars))["E"]
    assert [k for k, on in enumerate(got) if on] == [4]
    weekly = exit_signals(bars, t, Engine(weekly=[80.0] * 40), [1.0] * len(bars))["E"]
    assert [k for k, on in enumerate(weekly) if on] == [
        k for k in range(1, HORIZON + 1) if bars[t + k].date.weekday() == 4
    ]


def test_f_is_a_bearish_candle_at_a_ten_session_top() -> None:
    bars = quiet()
    put(bars, T + 3, high=10.5)  # a long upper shadow (body 0) at a new high
    put(bars, T + 8, high=10.3)  # a shadow, but under t+3's high
    flags = [False] * len(bars)
    flags[T + 15] = True
    put(bars, T + 15, high=10.6, close=10.6, open=10.0)  # a pattern from the engine at a new high, no shadow
    assert fired(bars, Engine(patterns={"bearish_engulfing": flags}))["F"] == [3, 15]


def test_f_takes_an_upper_shadow_exactly_twice_the_body_despite_float_rounding() -> None:
    bars = quiet()
    put(bars, T + 4, open=10.0, close=10.3, high=10.9, low=10.0)  # upper 0.6 = 2 x body 0.3, in decimals
    assert fired(bars)["F"] == [4]


def test_g_is_the_macd_crossing_under_its_signal() -> None:
    bars = quiet()
    line = [1.0] * len(bars)
    for d in range(T + 6, len(bars)):
        line[d] = -1.0
    assert fired(bars, Engine(macd=(line, [0.0] * len(bars))))["G"] == [6]


def test_h_is_a_close_under_the_lowest_low_of_the_ten_sessions_before() -> None:
    bars = quiet()
    put(bars, T + 7, close=9.85, low=9.8)
    assert fired(bars)["H"] == [7]


def test_i_is_a_high_volume_top_closing_in_the_lower_half() -> None:
    bars = quiet()
    put(bars, T + 5, high=10.4, close=10.0, open=10.0, volume=3000)
    put(bars, T + 9, high=10.6, close=10.5, open=10.0, volume=3000)  # closes in the upper half
    events = fired(bars)
    assert events["I"] == [5]
    assert events["F"] == [5]  # its upper shadow makes it a bearish candle at a top too


def test_j_is_a_stock_lagging_the_index_by_five_points() -> None:
    bars = quiet()
    market = [1.0] * len(bars)
    for d in range(T + 2, len(bars)):
        market[d] = 1.06  # the index gains 6% while the stock stays flat
    assert fired(bars, market=market)["J"] == list(range(2, 12))


def test_k_is_a_bearish_divergence_whose_second_high_is_after_t() -> None:
    bars = quiet()
    rsi = [50.0] * len(bars)
    put(bars, T - 5, close=11.0, high=11.0)  # H1, RSI 70
    rsi[T - 5] = 70.0
    put(bars, T + 3, close=11.2, high=11.2)  # H2, 1.8% higher, RSI 60
    rsi[T + 3] = 60.0
    assert fired(bars, Engine(rsi=rsi))["K"] == list(range(6, HORIZON + 1))  # from when H2 is a pivot, 3 later
    rsi[T + 3] = 75.0  # RSI confirms the new high: no divergence
    assert "K" not in fired(bars, Engine(rsi=rsi))


def test_k_ignores_a_second_high_before_t_plus_1() -> None:
    bars = quiet()
    rsi = [50.0] * len(bars)
    put(bars, T - 12, close=11.0, high=11.0)
    rsi[T - 12] = 70.0
    put(bars, T - 4, close=11.2, high=11.2)
    rsi[T - 4] = 60.0
    assert "K" not in fired(bars, Engine(rsi=rsi))


def test_exit_signals_refuse_a_short_window() -> None:
    with pytest.raises(ValueError, match="before t"):
        exit_signals(quiet(T + HORIZON), T, Engine(), [1.0] * (T + HORIZON))


def events_at(**ks: list[int]) -> dict[str, list[bool]]:
    return {name: [k in ks.get(name, []) for k in range(HORIZON + 1)] for name in NAMES}


def test_signal_sale_needs_five_different_signals_within_ten_sessions() -> None:
    bars = quiet()
    put(bars, T + 9, open=10.2)
    five = {"A": [2], "B": [5, 6], "C": [8], "D": [7], "E": [3]}
    got = signal_sale(bars, T, events_at(**five))
    assert (got.session, got.price, got.reason, got.signal) == (9, 10.2, "signals", 8)
    assert signal_sale(bars, T, events_at(**five), without={"A"}).reason == "hold"
    assert signal_sale(bars, T, events_at(**{**five, "A": [1], "C": [11]})).reason == "hold"  # A 10 sessions before C
    assert signal_sale(bars, T, events_at(**dict.fromkeys("ABCDEF", [2]))).session == 3  # before the shares arrive
    assert signal_sale(bars, T, events_at(A=[2], B=[5], C=[8]), k_min=3).signal == 8  # another k, for the rates


def test_weekly_drops_a_partial_first_week_and_waits_out_a_holiday_friday() -> None:
    days = weekdays(16, MONDAY + dt.timedelta(days=2))  # starts on a Wednesday
    days = [day for day in days if day != MONDAY + dt.timedelta(days=18)]  # the third Friday is a holiday
    bars = [Bar(day, 10.0, 10.0, 9.0 + n / 100, 10.0, 1000) for n, day in enumerate(days)]
    known = _weekly(bars)
    completion = {bars[index].date: len(lows) for index, (lows, _) in known.items()}
    assert completion == {
        MONDAY + dt.timedelta(days=11): 1,  # Friday of the first whole week
        MONDAY + dt.timedelta(days=21): 2,  # the Monday after the holiday Friday
    }


def test_k_needs_an_earlier_high_and_weekly_needs_bars() -> None:
    bars = quiet()
    put(bars, T + 3, close=11.2, high=11.2)  # a lone pivot high after t
    assert "K" not in fired(bars)
    put(bars, T - 5, close=11.0, high=11.0)
    rsi: Series = [50.0] * len(bars)
    rsi[T - 5] = None  # an RSI still warming up at H1
    assert "K" not in fired(bars, Engine(rsi=rsi))
    assert _weekly([]) == {}
