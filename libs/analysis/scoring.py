"""The scoring table: one row per indicator (id, theme, maximum, minimum rows, raw feature, curve).

Changing a weight or a threshold edits one row. Features live in `features.py`, gates and flags in `gates.py`.
Every number here is a placeholder to be tuned once the real score distribution is visible.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Literal

from libs.analysis import features, patterns
from libs.analysis.features import Candles, Curve, Detection, ramp
from libs.analysis.models import IndicatorResult, IndicatorStatus, Theme
from libs.indicators import Indicators

Raw = float | Detection | None  # a number, a strength with its facts (#12, #22-#24), or None = cannot be computed
Feature = Callable[[Candles, Indicators], Raw]  # candles and the engine -> raw


def percentile_rank(value: float, values: list[float]) -> float:
    """Position of `value` among `values` (it is one): 0 lowest, 1 highest, ties share the middle, alone = 0.5."""
    if len(values) == 1:
        return 0.5
    below = sum(other < value for other in values)
    equal = sum(other == value for other in values)
    return (below + (equal - 1) / 2) / (len(values) - 1)


@dataclass(frozen=True)
class Indicator:
    id: int
    theme: Theme
    max_points: float
    min_rows: int  # fewer rows than this: the indicator is unavailable (warm-up and lookback)
    raw_name: str  # key of the raw value in the output
    feature: Feature
    curve: Curve = ramp(0, 1)
    rank: Literal["high", "low"] | None = None  # ranked across the shortlist instead of using the curve


def metadata() -> dict:
    """The weights behind a score, stored with every ranking row: they are placeholders to tune, so a stored score must
    say which weights produced it. The curves' thresholds are closures and are not included."""
    return {
        "weights": [
            {"id": i.id, "theme": i.theme, "name": i.raw_name, "max_points": i.max_points, "min_rows": i.min_rows}
            for i in INDICATORS
        ]
    }


def pure(feature: Callable[[Candles], Raw]) -> Feature:
    """A feature that only looks at the candles: drop the engine argument the runner passes."""
    return lambda candles, _engine: feature(candles)


RSI_OVERSOLD = 30


def oversold(rsi: float) -> float:
    """#8, #25, #26: all the points under RSI_OVERSOLD, none from it up."""
    return float(rsi < RSI_OVERSOLD)


# The table of 2026-12-03 (user): #4 (SMA50 change), #6 and #7 (20- and 60-session returns, ranked) and #17 (close vs
# the 250-session high) dropped; #8 from RSI 55-70 to RSI under 30, with #25 and #26 on weekly and monthly RSI; #24
# with a volume bonus; #27 new; the weights of #2, #5, #9, #10, #12-#15 and #20 changed to keep 100.
INDICATORS = [
    Indicator(1, Theme.TREND, 3, 20, "close_vs_sma20", partial(features.close_vs_sma, window=20), ramp(0, 0.03)),
    Indicator(2, Theme.TREND, 3, 50, "close_vs_sma50", partial(features.close_vs_sma, window=50), ramp(0, 0.05)),
    Indicator(3, Theme.TREND, 4, 50, "sma20_above_sma50", features.sma_short_above_long),
    Indicator(5, Theme.TREND, 3, 200, "close_vs_sma200", partial(features.close_vs_sma, window=200), ramp(0, 0.10)),
    Indicator(8, Theme.MOMENTUM, 3, 45, "rsi14", features.rsi_value, oversold),
    Indicator(9, Theme.MOMENTUM, 2, 70, "ppo_histogram", features.ppo_histogram_now, ramp(0, 0.005)),
    Indicator(10, Theme.MOMENTUM, 2, 55, "ppo_histogram_change", features.ppo_histogram_change, ramp(0, 0.003)),
    Indicator(11, Theme.MOMENTUM, 2, 70, "sessions_since_cross", features.ppo_cross_age, ramp(6, 1)),
    Indicator(12, Theme.MONEY_FLOW, 12, 11, "volume_vs_average", pure(features.up_day_volume_ratio), ramp(1, 2)),
    Indicator(13, Theme.MONEY_FLOW, 4, 21, "up_down_volume_ratio", pure(features.up_down_volume_ratio), ramp(1, 2)),
    Indicator(14, Theme.MONEY_FLOW, 3, 21, "turnover_ratio", pure(features.turnover_ratio), ramp(1, 1.5)),
    Indicator(15, Theme.MONEY_FLOW, 3, 1, "close_location", pure(features.close_location), ramp(0.5, 0.9)),
    Indicator(16, Theme.POSITION, 2, 11, "close_vs_prior_high", pure(features.close_vs_prior_high), ramp(0.93, 1)),
    Indicator(18, Theme.POSITION, 4, 20, "higher_lows", pure(features.higher_lows), ramp(0, 0.03)),
    Indicator(19, Theme.RISK, 4, 20, "close_vs_sma20", partial(features.close_vs_sma, window=20), ramp(0.18, 0.08)),
    Indicator(20, Theme.RISK, 2, 21, "return_volatility", features.return_volatility, rank="low"),
    Indicator(21, Theme.RISK, 3, 21, "no_distribution_day", pure(features.no_distribution_day)),
    # #22 and #23 counted only while SMA50 was not falling until 2026-12-03 (user: the uptrend gate is dropped)
    Indicator(22, Theme.REVERSAL, 5, 60, "rsi_divergence", patterns.rsi_divergence),
    Indicator(23, Theme.REVERSAL, 5, 60, "candle_pattern", patterns.candle_pattern),
    Indicator(24, Theme.POSITION, 8, 70, "trendline_breakout", patterns.trendline_breakout),
    # weekly and monthly: the features need the dates and enough completed periods, else None (unavailable)
    Indicator(25, Theme.MOMENTUM, 5, 1, "rsi14_week", partial(features.period_rsi, period=features.week), oversold),
    Indicator(26, Theme.MOMENTUM, 8, 1, "rsi14_month", partial(features.period_rsi, period=features.month), oversold),
    Indicator(27, Theme.POSITION, 10, 1, "weekly_close_up", patterns.weekly_close_up),
]
assert sum(indicator.max_points for indicator in INDICATORS) == 100


def raw_values(candles: Candles, engine: Indicators) -> dict[int, Raw]:
    """Raw value of every indicator; None = unavailable (too few rows, or the feature cannot be computed)."""
    return {
        indicator.id: indicator.feature(candles, engine) if len(candles) >= indicator.min_rows else None
        for indicator in INDICATORS
    }


def percentile_ranks(raw_by_symbol: dict[str, dict[int, Raw]]) -> dict[str, dict[int, float]]:
    """Second pass for the ranked indicators (#20; #6 and #7 too until 2026-12-03): rank each symbol among the
    symbols that have a value."""
    ranks: dict[str, dict[int, float]] = {symbol: {} for symbol in raw_by_symbol}
    for indicator in INDICATORS:
        if indicator.rank is None:
            continue
        values = {symbol: raw[indicator.id] for symbol, raw in raw_by_symbol.items() if raw[indicator.id] is not None}
        for symbol, value in values.items():
            ranks[symbol][indicator.id] = percentile_rank(value, list(values.values()))
    return ranks


def _result(
    indicator: Indicator,
    status: IndicatorStatus,
    points: float = 0,
    raw: dict[str, float | int | str | None] | None = None,
) -> IndicatorResult:
    return IndicatorResult(
        id=indicator.id,
        theme=indicator.theme,
        status=status,
        points=points,
        max_points=indicator.max_points,
        raw=raw or {},
    )


def score_indicators(raw: dict[int, Raw], ranks: dict[int, float]) -> list[IndicatorResult]:
    """Points of every indicator of one symbol. `ranks` = that symbol's entry of `percentile_ranks`."""
    results = []
    for indicator in INDICATORS:
        value = raw[indicator.id]
        if value is None:
            results.append(_result(indicator, IndicatorStatus.UNAVAILABLE))
        else:
            number, details = (value.strength, value.details) if isinstance(value, Detection) else (value, {})
            facts = {indicator.raw_name: number, **details}  # a detail of that name replaces the strength (#12)
            if indicator.rank is None:
                share = indicator.curve(number)
            else:
                rank = ranks[indicator.id]
                facts["percentile"] = rank
                share = rank if indicator.rank == "high" else 1 - rank
            results.append(_result(indicator, IndicatorStatus.SCORED, indicator.max_points * share, facts))
    return results
