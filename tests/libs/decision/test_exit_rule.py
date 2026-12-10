import datetime as dt
from typing import NamedTuple

import pytest

from libs.decision.exit_rule import (
    ARRIVAL,
    VOLUME_SESSIONS,
    distribution_days,
    paired,
    sale,
)
from libs.decision.outcome import HORIZON

T = VOLUME_SESSIONS  # the call's session: enough bars before it for a volume average


class Bar(NamedTuple):
    open: float
    close: float
    volume: int


def flat(n: int = T + HORIZON + 1) -> list[Bar]:
    return [Bar(10.0, 10.0, 1000) for _ in range(n)]


def fall(bars: list[Bar], d: int, change: float = -0.04, volume: int = 2000) -> None:
    """Make bars[d] close `change` below bars[d - 1], on `volume`; the bars after keep the new level."""
    level = bars[d - 1].close * (1 + change)
    bars[d] = Bar(bars[d - 1].close, level, volume)
    for n in range(d + 1, len(bars)):
        bars[n] = Bar(level, level, bars[n].volume)


def test_distribution_day_needs_the_fall_and_the_volume() -> None:
    bars = flat()
    fall(bars, T + 1)  # -4% on twice the volume
    fall(bars, T + 4, change=-0.02)  # too small a fall
    fall(bars, T + 7, volume=1400)  # too little volume: under 1.5x the average (which includes the day)
    fall(bars, T + 10, change=-0.031, volume=1800)  # just past both bounds (1.5x the average is 1740)
    days = distribution_days(bars)
    assert [d - T for d, is_day in enumerate(days) if is_day] == [1, 10]


def test_no_distribution_day_before_a_whole_volume_window_or_on_zero_volume() -> None:
    bars = flat()
    fall(bars, 5)
    assert not any(distribution_days(bars)[:VOLUME_SESSIONS])
    quiet = [Bar(10.0, 10.0, 0) for _ in range(T + 2)]
    quiet[-1] = Bar(10.0, 9.0, 0)
    assert not any(distribution_days(quiet))


def test_hold_sells_at_the_close_of_t_plus_horizon() -> None:
    bars = flat()
    bars[T + HORIZON] = Bar(10.0, 11.0, 1000)
    got = sale(bars, T)
    assert got == (HORIZON, 11.0, "hold", None, False)
    assert got.strategy_return(bars[T + 1].open) == pytest.approx(0.1)


def test_two_distribution_days_five_sessions_apart_start_no_phase() -> None:
    bars = flat()
    fall(bars, T + 3)
    fall(bars, T + 8)  # 5 sessions after t+3: not within the same 5 sessions
    assert distribution_days(bars)[T + 3] and distribution_days(bars)[T + 8]
    assert sale(bars, T).reason == "hold"


def test_both_bounds_are_inclusive_despite_float_rounding() -> None:
    bars = flat()
    bars[T + 5] = Bar(10.0, 11.5, 1000)  # exactly +15%: 0.1499999999999999 in floats
    assert sale(bars, T).reason == "take_profit"
    bars = [Bar(30.0, 30.0, 1000) for _ in range(T + HORIZON + 1)]
    bars[T + 2] = Bar(30.0, 29.1, 2000)  # exactly -3%: -0.029999999999999916 in floats
    for n in range(T + 3, len(bars)):
        bars[n] = Bar(29.1, 29.1, 1000)
    bars[T + 4] = Bar(29.1, 29.1 * 0.96, 2000)
    for n in range(T + 5, len(bars)):
        bars[n] = Bar(29.1 * 0.96, 29.1 * 0.96, 1000)
    assert distribution_days(bars)[T + 2]
    assert sale(bars, T)[1:4] == (29.1 * 0.96, "distribution", 4)


def test_take_profit_sells_at_the_next_open() -> None:
    bars = flat()
    bars[T + 5] = Bar(10.0, 11.6, 1000)  # +16% from the entry (10.0) on a close
    bars[T + 6] = Bar(11.2, 11.0, 1000)
    assert sale(bars, T) == (6, 11.2, "take_profit", 5, False)
    assert sale(bars, T, take_profit=False).reason == "hold"


def test_a_signal_before_the_shares_arrive_sells_at_the_close_of_t_plus_arrival() -> None:
    bars = flat()
    bars[T + 1] = Bar(10.0, 12.0, 1000)
    bars[T + ARRIVAL] = Bar(11.0, 11.6, 1000)
    assert sale(bars, T) == (ARRIVAL, 11.6, "take_profit", 1, False)


def test_distribution_phase_needs_two_days_within_five_sessions_from_t_plus_1() -> None:
    bars = flat()
    fall(bars, T)  # on t: does not count
    fall(bars, T + 4)  # within 5 sessions of t, but alone after t+1
    fall(bars, T + 10)  # 6 sessions after t+4: too far
    fall(bars, T + 14)  # 4 sessions after t+10: the phase starts at its close
    got = sale(bars, T)
    assert (got.session, got.reason, got.signal) == (15, "distribution", 14)
    assert got.price == bars[T + 15].open
    assert sale(bars, T, distribution=False).reason == "hold"


def test_a_signal_on_t_plus_horizon_moves_nothing_and_a_floor_open_is_flagged() -> None:
    bars = flat()
    bars[T + HORIZON] = Bar(10.0, 11.6, 1000)
    assert sale(bars, T).reason == "hold"
    bars = flat()
    bars[T + 5] = Bar(10.0, 11.6, 1000)
    bars[T + 6] = Bar(10.79, 10.8, 1000)  # -7% from 11.6: the floor
    assert sale(bars, T).at_floor


def test_sale_refuses_a_short_window() -> None:
    with pytest.raises(ValueError, match="before t"):
        sale(flat(T + HORIZON), T)


def test_paired_t_stat_on_non_overlapping_sessions() -> None:
    start = dt.date(2026, 1, 1)
    # every offset has 3 sessions, one per HORIZON, with session means 0.01, 0.02 and 0.03
    per_session = {start + dt.timedelta(days=n): [0.02 * (n // HORIZON + 1), 0.0] for n in range(3 * HORIZON)}
    per_session[start - dt.timedelta(days=1)] = []  # a session without calls is left out
    got = paired(per_session)
    assert got.sessions == 3 * HORIZON
    assert got.mean == pytest.approx(0.02)
    assert got.t == pytest.approx(0.02 / (0.01 / 3**0.5))


def test_paired_without_spread_has_no_t_stat() -> None:
    assert paired({dt.date(2026, 1, 1): [0.01]}).t is None
    assert paired({}).sessions == 0
