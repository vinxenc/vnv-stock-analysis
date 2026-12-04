import pytest

from libs.analysis import patterns, scoring
from libs.analysis.features import Candles, Detection
from libs.analysis.models import IndicatorResult, IndicatorStatus, Theme
from libs.analysis.scoring import INDICATORS, oversold, percentile_rank, ramp
from libs.indicators import TalibIndicators
from tests.libs.analysis.fakes import StubIndicators

ENGINE = TalibIndicators()
IDS = [1, 2, 3, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27]


def test_table_is_complete_and_adds_up_to_100() -> None:
    """The table of 2026-12-03 (user): #4, #6, #7 and #17 dropped, #25 to #27 new."""
    assert [indicator.id for indicator in INDICATORS] == IDS
    assert sum(indicator.max_points for indicator in INDICATORS) == 100
    totals = {theme: sum(item.max_points for item in INDICATORS if item.theme == theme) for theme in Theme}
    assert totals == {
        Theme.TREND: 13,
        Theme.MOMENTUM: 22,
        Theme.MONEY_FLOW: 22,
        Theme.POSITION: 24,
        Theme.RISK: 9,
        Theme.REVERSAL: 10,
    }


def test_the_trendline_volume_bonus_is_six_points_of_volume() -> None:
    """#24's bonus reads #12 itself: its ratio threshold must be where #12 earns 6 of its 12 points."""
    volume = next(indicator for indicator in INDICATORS if indicator.id == 12)
    assert volume.max_points * volume.curve(patterns.BONUS_RATIO) == pytest.approx(6)
    trendline = next(indicator for indicator in INDICATORS if indicator.id == 24)
    assert trendline.max_points * patterns.LINE_SHARE == 5 and trendline.max_points * patterns.BONUS_SHARE == 3


@pytest.mark.parametrize(
    ("value", "share"),
    [(-1, 0.0), (0, 0.0), (0.015, 0.5), (0.03, 1.0), (9, 1.0)],  # ramp(0, 0.03): clamped both ends
)
def test_ramp_clamps(value: float, share: float) -> None:
    assert ramp(0, 0.03)(value) == pytest.approx(share)


@pytest.mark.parametrize(("value", "share"), [(0.0, 1.0), (0.08, 1.0), (0.13, 0.5), (0.18, 0.0), (0.5, 0.0)])
def test_ramp_with_start_above_end_prefers_lower_values(value: float, share: float) -> None:
    assert ramp(0.18, 0.08)(value) == pytest.approx(share)  # #19: full at <= +8%, none at >= +18%


@pytest.mark.parametrize(("rsi", "share"), [(10, 1.0), (29.9, 1.0), (30, 0.0), (62, 0.0)])
def test_oversold_gives_all_the_points_under_30(rsi: float, share: float) -> None:
    assert oversold(rsi) == share


def test_percentile_rank() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert [percentile_rank(value, values) for value in values] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert percentile_rank(7.0, [7.0]) == 0.5  # alone in the shortlist
    assert percentile_rank(2.0, [1.0, 2.0, 2.0, 3.0]) == pytest.approx(0.5)  # ties share the middle: (1 + 0.5) / 3
    assert percentile_rank(1.0, [1.0, 1.0]) == 0.5


def candles(count: int, close: float = 100.0) -> Candles:
    return Candles([close] * count, [close] * count, [close] * count, [close] * count, [1000.0] * count)


def test_minimum_rows_decide_availability() -> None:
    assert scoring.raw_values(candles(0), ENGINE).keys() == set(IDS)
    assert all(value is None for value in scoring.raw_values(candles(0), ENGINE).values())
    available = {id_: value is not None for id_, value in scoring.raw_values(candles(60), ENGINE).items()}
    # 60 rows of a flat price: out are #5 (200 rows), #9, #11, #24 (70 rows), two that a flat price cannot compute:
    # #13 (nothing moved) and #15 (high == low), and the weekly and monthly ones, which need dates (#25 to #27)
    assert [id_ for id_, ok in available.items() if not ok] == [5, 9, 11, 13, 15, 24, 25, 26, 27]
    # #10 needs 55 rows (a TA-Lib value exists earlier), #8 needs 45: both are in at 60
    assert available[8] and available[10]


def test_warm_up_minimums_beat_a_value_that_exists_earlier() -> None:
    """RSI has a value at 15 rows, but #8 needs 45: it must stay unavailable."""
    raw = scoring.raw_values(candles(30), ENGINE)
    assert raw[8] is None
    assert raw[1] is not None  # SMA20 is fine with 30 rows


def test_percentile_ranks_use_only_symbols_that_have_the_value() -> None:
    raw = {"LOW": {20: 0.05}, "MID": {20: 0.02}, "TOP": {20: 0.01}, "NONE": {20: None}}
    full = {indicator.id: None for indicator in INDICATORS}
    ranks = scoring.percentile_ranks({symbol: {**full, **values} for symbol, values in raw.items()})
    assert ranks["LOW"][20] == 1.0 and ranks["MID"][20] == 0.5 and ranks["TOP"][20] == 0.0  # scoring flips it
    assert ranks["NONE"] == {}  # only the symbols that have the value are ranked


def test_score_indicators() -> None:
    raw: dict[int, float | None] = {indicator.id: None for indicator in INDICATORS}
    raw.update({1: 0.015, 3: 1.0, 8: 25.0, 19: 0.13, 20: 0.02, 26: 45.0})  # #1 half, #3 yes, #20 ranked, #19 half
    results = {result.id: result for result in scoring.score_indicators(raw, {20: 0.25})}
    assert results[1].points == pytest.approx(1.5)
    assert results[1].raw == {"close_vs_sma20": 0.015}
    assert results[3].points == 4
    assert results[8].points == 3 and results[8].raw == {"rsi14": 25.0}  # under 30: all of it
    assert results[26].points == 0 and results[26].status == IndicatorStatus.SCORED  # 45 is not oversold
    assert results[20].points == pytest.approx(1.5)  # 2 x (1 - 0.25): lower volatility is better
    assert results[20].raw == {"return_volatility": 0.02, "percentile": 0.25}
    assert results[19].points == pytest.approx(2.0)
    assert results[2].status == IndicatorStatus.UNAVAILABLE
    assert results[2].points == 0 and results[2].raw == {}
    assert len(results) == 23


def test_volume_counts_only_on_an_up_day_but_the_output_always_shows_the_real_ratio() -> None:
    def volume(ratio: float, up: bool) -> IndicatorResult:
        raw: dict[int, float | Detection | None] = {indicator.id: None for indicator in INDICATORS}
        raw[12] = Detection(ratio if up else 0.0, {"volume_vs_average": ratio, "up_day": float(up)})
        return {result.id: result for result in scoring.score_indicators(raw, {})}[12]

    up_day, down_day = volume(1.5, up=True), volume(1.5, up=False)
    assert up_day.points == pytest.approx(6.0)  # 12 x half of the 1x -> 2x ramp
    assert up_day.raw == {"volume_vs_average": 1.5, "up_day": 1.0}
    assert down_day.points == 0
    assert down_day.raw == {"volume_vs_average": 1.5, "up_day": 0.0}  # the ratio, not the 0 the score used


def test_the_engine_is_injected_not_imported() -> None:
    """Swapping the library is passing another `Indicators`: RSI #8 and the SMA gap #1 follow the engine given."""
    flat = candles(60)
    engine_a = scoring.raw_values(flat, StubIndicators(50.0))
    assert engine_a[8] == 50.0  # rsi
    assert engine_a[1] == pytest.approx(100 / 50 - 1)  # close 100 over an "SMA" of 50
    assert engine_a[16] == 1.0  # a candles-only feature does not use the engine: close 100 over a high of 100
    assert scoring.raw_values(flat, ENGINE)[1] == 0.0  # the real engine on the same candles: a flat price, no gap


def full_raw(**raw: float | Detection | None) -> dict[int, float | Detection | None]:
    """Every indicator unavailable except the ones given as `r4=...`."""
    base: dict[int, float | Detection | None] = {indicator.id: None for indicator in INDICATORS}
    base.update({int(name[1:]): value for name, value in raw.items()})
    return base


def by_id(raw: dict[int, float | Detection | None]) -> dict[int, IndicatorResult]:
    return {result.id: result for result in scoring.score_indicators(raw, {})}


@pytest.mark.parametrize("sma50_change", [0.01, -0.01, None])
def test_reversal_indicators_count_whatever_sma50_does(sma50_change: float | None) -> None:
    """No uptrend gate since 2026-12-03 (user): a falling or unknown SMA50 no longer blocks #22 and #23."""
    found = Detection(0.5, {"pattern": "engulfing"})
    results = by_id(full_raw(r4=sma50_change, r22=found, r23=found))
    assert results[22].status == results[23].status == IndicatorStatus.SCORED
    assert results[22].points == results[23].points == pytest.approx(2.5)  # 5 x 0.5
    assert results[22].raw == {"rsi_divergence": 0.5, "pattern": "engulfing"}  # the facts travel with the points


def test_the_shapes_score_their_strength_and_an_unavailable_one_stays_unavailable() -> None:
    results = by_id(full_raw(r24=Detection(1.0, {"touches": 3}), r22=None))
    assert results[24].status == IndicatorStatus.SCORED and results[24].points == 8
    assert results[24].raw == {"trendline_breakout": 1.0, "touches": 3}
    assert results[22].status == IndicatorStatus.UNAVAILABLE
