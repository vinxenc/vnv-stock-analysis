import datetime as dt
from pathlib import Path

import pytest

from libs.decision.candidates import Bar
from libs.decision.forecast import BARS, HORIZON, MODELS, ForecastDecider, above, from_quantiles, threshold
from libs.decision.models import Decider, Verdict
from tests.libs.decision.fakes import DAY, write_history
from tests.libs.decision.test_llm import Messages, candidates

LEVELS = (0.1, 0.5, 0.9)


def test_above_reads_the_probability_between_the_quantiles() -> None:
    assert above(LEVELS, [100, 103, 106], 103) == pytest.approx(0.5)
    assert above(LEVELS, [100, 102, 106], 104) == pytest.approx(0.3)  # halfway from 0.5 to 0.9
    assert above(LEVELS, [106, 100, 103], 103) == pytest.approx(0.5)  # crossed quantiles are sorted first


def test_above_is_clipped_to_the_outermost_levels() -> None:
    assert above(LEVELS, [100, 101, 102], 110) == pytest.approx(0.1)
    assert above(LEVELS, [100, 101, 102], 90) == pytest.approx(0.9)


def test_the_threshold_is_ten_percent_above_the_last_close() -> None:
    """`hit10_20`: the close of t+20 against 1.10 x the close of t (Phase 6 step 3)."""
    bar = Bar(date=DAY, open=10, high=10, low=10, close=20, volume=1)
    assert threshold([bar]) == pytest.approx(22.0)


def test_the_forecast_deciders_answer_the_20_session_question_under_new_names() -> None:
    assert HORIZON == 20
    assert [name for name, _ in MODELS.values()] == [
        "amazon/chronos-2-hit10_20",
        "NX-AI/TiRex-2-hit10_20",
        "NeoQuasar/Kronos-base-hit10_20",
    ]


def test_one_decision_per_candidate_from_the_bars_up_to_the_session(tmp_path: Path) -> None:
    picked = candidates(tmp_path, "HPG", "FPT")  # writes 70 bars each: replaced by 300, a week of them after DAY
    later = DAY + dt.timedelta(days=7)  # as a late run finds them: never given to the model
    write_history(tmp_path, "HPG", count=300, end=later)
    write_history(tmp_path, "FPT", count=300, end=later)
    seen = []

    def forecast(series: list[list[Bar]]) -> list[float]:
        seen.extend(series)
        return [(0.62, {"quantiles_20": {"0.5": 21.0}}), (0.2, {"paths_20": [19.5, 20.1]})]

    decider = ForecastDecider("fake/forecast", forecast, tmp_path, Messages())
    decisions = decider.decide_all(DAY, picked)
    assert (decider.kind, decider.model_name) == (Decider.FORECAST, "fake/forecast")
    assert [len(bars) for bars in seen] == [BARS, BARS]  # the last BARS of 300
    assert all(bars[-1].date == DAY for bars in seen)
    assert (decisions["HPG"].decision, decisions["HPG"].probability) == (Verdict.BUY, 0.62)
    assert (decisions["FPT"].decision, decisions["FPT"].reason) == (Verdict.SKIP, None)
    hpg = {"bars": BARS, "first_bar": str(seen[0][0].date), "close": seen[0][-1].close, "quantiles_20": {"0.5": 21.0}}
    assert decisions["HPG"].input == hpg  # the forecast itself is stored, so it can be scored later
    assert decisions["FPT"].input["paths_20"] == [19.5, 20.1]


def test_a_candidate_without_a_bar_on_the_session_fails(tmp_path: Path) -> None:
    picked = candidates(tmp_path, "HPG")
    write_history(tmp_path, "HPG", end=DAY - dt.timedelta(days=1))  # its history now ends the day before
    with pytest.raises(RuntimeError, match="HPG has no bar on"):
        ForecastDecider("fake/f", lambda s: [(0.5, {})] * len(s), tmp_path, Messages()).decide_all(DAY, picked)


def test_no_candidate_forecasts_nothing(tmp_path: Path) -> None:
    def forecast(_series: list[list[Bar]]) -> list[float]:
        raise AssertionError("not called")

    assert ForecastDecider("fake/f", forecast, tmp_path, Messages()).decide_all(DAY, []) == {}


def test_from_quantiles_keeps_the_sorted_forecast_and_reads_the_probability() -> None:
    bar = Bar(date=DAY, open=100, high=100, low=100, close=100, volume=1)
    probability, forecast = from_quantiles(LEVELS, [113, 107, 110], [bar])
    assert probability == pytest.approx(0.5)  # the median forecast is the threshold, 110
    assert forecast == {"quantiles_20": {"0.1": 107.0, "0.5": 110.0, "0.9": 113.0}}
