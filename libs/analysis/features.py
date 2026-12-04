"""Raw features: one small function per indicator, `Candles -> number or None`. They know nothing about points.

Rows are sessions, ascending; index -1 is the session analysed. A function may assume the history is long enough
(the minimum rows of the scoring table are checked before it is called); `None` means "cannot be computed" (a zero
average, a candle with no range). A feature that needs a moving average, RSI and so on takes the `Indicators` engine
as its second parameter and never imports a library; the others only look at the candles. Conventions follow the
plan's minimum-rows column: "N + 1 rows" means N sessions before today, or N one-day changes.
"""

import datetime as dt
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field

from libs.db.models import Price
from libs.indicators import Indicators

Curve = Callable[[float], float]  # raw value -> share of the maximum points, 0..1


def ramp(start: float, end: float) -> Curve:
    """0 at `start`, 1 at `end`, linear between, clamped. `start > end` makes lower values better."""
    return lambda value: min(1.0, max(0.0, (value - start) / (end - start)))


UP_DOWN_CAP = 10.0  # up/down volume ratio when nothing was sold: well above the ramp's top, finite for the JSON
CROSS_AGE_CAP = 6.0  # a MACD cross older than this scores nothing, so the age stops counting here


@dataclass(frozen=True)
class Detection:
    """What a feature found beyond one number: the strength the curve scores (0..1 for the shapes #22-#24) and the
    facts behind it for the output. A fact named like the indicator replaces the strength in the output (#12)."""

    strength: float
    details: dict[str, float | int | str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Candles:
    open: list[float]
    high: list[float]
    low: list[float]
    close: list[float]
    volume: list[float]
    dates: list[dt.date] = field(default_factory=list)  # empty: the weekly and monthly features cannot be computed

    @classmethod
    def from_prices(cls, rows: list[Price]) -> "Candles":
        return cls(
            [row.open for row in rows],
            [row.high for row in rows],
            [row.low for row in rows],
            [row.close for row in rows],
            [float(row.volume) for row in rows],
            [row.date for row in rows],
        )

    def __len__(self) -> int:
        return len(self.close)


def mean(values: list[float]) -> float:
    return sum(values) / len(values)


Period = Callable[[dt.date], Hashable]  # a day -> the key of its week or month


def week(day: dt.date) -> Hashable:
    return day.isocalendar()[:2]


def month(day: dt.date) -> Hashable:
    return day.year, day.month


def _weekday_beside(day: dt.date, step: int, period: Period) -> bool:
    """Whether `day`'s period has a weekday (Monday to Friday) after it (`step` 1) or before it (`step` -1)."""
    key = period(day)
    day += dt.timedelta(days=step)
    while period(day) == key:
        if day.weekday() < 5:
            return True
        day += dt.timedelta(days=step)
    return False


def completed(candles: Candles, period: Period) -> Candles:
    """The whole weeks or months of the candles, each dated by its last session. The period of the last row (today) is
    left out while a weekday of it is still to come, the first one while a weekday of it came before the first row.
    The calendar is Monday to Friday: a holiday Friday leaves its Thursday's week open until the next week starts
    (`candidates.weekly_bars` uses the market's calendar instead)."""
    groups: dict[Hashable, list[int]] = {}
    for index, day in enumerate(candles.dates):
        groups.setdefault(period(day), []).append(index)
    if candles.dates and _weekday_beside(candles.dates[-1], 1, period):
        groups.pop(period(candles.dates[-1]))
    if candles.dates and _weekday_beside(candles.dates[0], -1, period):
        groups.pop(period(candles.dates[0]), None)
    rows = list(groups.values())
    return Candles(
        [candles.open[group[0]] for group in rows],
        [max(candles.high[index] for index in group) for group in rows],
        [min(candles.low[index] for index in group) for group in rows],
        [candles.close[group[-1]] for group in rows],
        [sum(candles.volume[index] for index in group) for group in rows],
        [candles.dates[group[-1]] for group in rows],
    )


def _is_up(candles: Candles, index: int) -> bool:
    return candles.close[index] > candles.close[index - 1]


# Trend (#1-#5; #4 was dropped on 2026-12-03)


def close_vs_sma(candles: Candles, engine: Indicators, window: int) -> float | None:
    """#1, #2, #5, #19: close / SMA(window) - 1."""
    average = engine.sma(candles.close, window)[-1]
    return None if average is None else candles.close[-1] / average - 1


def sma_short_above_long(candles: Candles, engine: Indicators, short: int = 20, long: int = 50) -> float | None:
    """#3: 1.0 when SMA20 >= SMA50, else 0.0."""
    short_average = engine.sma(candles.close, short)[-1]
    long_average = engine.sma(candles.close, long)[-1]
    if short_average is None or long_average is None:
        return None
    return float(short_average >= long_average)


# Momentum (#8-#11, #25, #26; #6 and #7 were dropped on 2026-12-03)


def rsi_value(candles: Candles, engine: Indicators, window: int = 14) -> float | None:
    """#8: Wilder RSI of today."""
    return engine.rsi(candles.close, window)[-1]


def period_rsi(candles: Candles, engine: Indicators, period: Period, window: int = 14) -> float | None:
    """#25, #26: Wilder RSI of the last completed week or month (`completed`); None with too few of them."""
    if not candles.dates:
        return None
    closes = completed(candles, period).close
    return engine.rsi(closes, window)[-1] if len(closes) > window else None


def ppo_histogram_now(candles: Candles, engine: Indicators) -> float | None:
    """#9: PPO histogram of today (fraction of price)."""
    return engine.ppo_histogram(candles.close)[-1]


def ppo_histogram_change(candles: Candles, engine: Indicators, lag: int = 3) -> float | None:
    """#10: PPO histogram today - `lag` sessions ago."""
    histogram = engine.ppo_histogram(candles.close)
    now, before = histogram[-1], histogram[-1 - lag]
    return None if now is None or before is None else now - before


def ppo_cross_age(candles: Candles, engine: Indicators) -> float:
    """#11: sessions since the PPO histogram turned positive (0 = today), CROSS_AGE_CAP if it is not positive now."""
    histogram = engine.ppo_histogram(candles.close)
    age = 0
    while age < len(histogram) and (value := histogram[-1 - age]) is not None and value > 0:
        age += 1
    return min(float(age - 1), CROSS_AGE_CAP) if age else CROSS_AGE_CAP


# Money flow (#12-#15)


def up_day_volume_ratio(candles: Candles, window: int = 10) -> Detection | None:
    """#12: today's volume / average volume of the `window` sessions before today, which counts only on an up day: the
    strength is that ratio, or 0 when today is not an up day. The output shows the real ratio (`volume_vs_average`)
    and `up_day` instead of the strength, so a 0 is never read as "no volume"."""
    average = mean(candles.volume[-1 - window : -1])
    if average == 0:
        return None
    ratio = candles.volume[-1] / average
    up = _is_up(candles, len(candles) - 1)
    return Detection(ratio if up else 0.0, {"volume_vs_average": ratio, "up_day": float(up)})


def up_down_volume_ratio(candles: Candles, window: int = 20) -> float | None:
    """#13: volume on up days / volume on down days over the last `window` one-day changes (capped, None if no move)."""
    indexes = range(len(candles) - window, len(candles))
    up = sum(candles.volume[index] for index in indexes if _is_up(candles, index))
    down = sum(candles.volume[index] for index in indexes if candles.close[index] < candles.close[index - 1])
    if down == 0:
        return UP_DOWN_CAP if up > 0 else None
    return min(up / down, UP_DOWN_CAP)


def turnover_ratio(candles: Candles, short: int = 5, long: int = 20) -> float | None:
    """#14: average close x volume of the last `short` sessions / of the last `long` sessions (today included)."""
    turnover = [close * volume for close, volume in zip(candles.close, candles.volume, strict=True)]
    average = mean(turnover[-long:])
    return None if average == 0 else mean(turnover[-short:]) / average


def close_location(candles: Candles) -> float | None:
    """#15: (close - low) / (high - low) of today; None when high == low (locked at the ceiling or floor)."""
    span = candles.high[-1] - candles.low[-1]
    return None if span == 0 else (candles.close[-1] - candles.low[-1]) / span


# Position (#16, #18; #17 was dropped on 2026-12-03)


def close_vs_prior_high(candles: Candles, window: int = 10) -> float:
    """#16: close / highest high of the `window` sessions before today."""
    return candles.close[-1] / max(candles.high[-1 - window : -1])


def higher_lows(candles: Candles, window: int = 10) -> float:
    """#18: lowest low of the last `window` sessions / lowest low of the `window` before - 1."""
    return min(candles.low[-window:]) / min(candles.low[-2 * window : -window]) - 1


# Risk (#19-#21); #19 is close_vs_sma(window=20)


def return_volatility(candles: Candles, engine: Indicators, window: int = 20) -> float | None:
    """#20: standard deviation of the last `window` daily returns (ranked, lower is better)."""
    returns = [candles.close[index] / candles.close[index - 1] - 1 for index in range(1, len(candles))]
    return engine.stddev(returns, window)[-1]


def no_distribution_day(candles: Candles, lookback: int = 10, window: int = 20) -> float | None:
    """#21: 1.0, or 0.0 if a session of the last `lookback` fell >= 3% on volume >= 1.5x the `window` average."""
    average = mean(candles.volume[-window:])
    if average == 0:
        return None
    for index in range(len(candles) - lookback, len(candles)):
        fell = candles.close[index] / candles.close[index - 1] - 1 <= -0.03
        if fell and candles.volume[index] >= 1.5 * average:
            return 0.0
    return 1.0
