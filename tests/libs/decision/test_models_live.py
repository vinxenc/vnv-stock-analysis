"""The four torch models of Phase 2 step 5b on real weights (downloaded once from Hugging Face), on synthetic data:
`uv run --group tabicl --group forecast pytest -m live --no-cov -s tests/libs/decision/test_models_live.py`."""

import datetime as dt

import numpy as np
import pytest

from libs.decision import forecast, tabular
from libs.decision.candidates import Bar
from tests.libs.decision.test_tabular import fake_panel, sessions

pytestmark = pytest.mark.live


def series(lengths: tuple[int, ...] = (forecast.BARS, 180, 90, forecast.BARS)) -> list[list[Bar]]:
    """Histories of different lengths, as a recently listed candidate has."""
    rng = np.random.default_rng(0)
    out = []
    for length in lengths:
        closes = 20 * np.exp(np.cumsum(rng.normal(0, 0.02, length)))
        days = sessions(length, dt.date(2026, 11, 27))
        out.append(
            [
                Bar(date=d, open=c, high=c * 1.01, low=c * 0.99, close=c, volume=100_000)
                for d, c in zip(days, closes, strict=True)
            ]
        )
    return out


@pytest.mark.parametrize("name", ["chronos", "tirex", "kronos"])
def test_live_forecaster(name: str) -> None:
    answers = forecast.MODELS[name][1](series())
    assert len(answers) == 4 and all(0 <= p <= 1 for p, _ in answers)
    assert all(values.get("quantiles_20") or len(values["paths_20"]) == forecast.KRONOS_PATHS for _, values in answers)
    print(name, answers[0])


def test_live_tabicl() -> None:
    rows = fake_panel(120)
    days = sessions(120)
    train = [row for row in rows if row["date"] < days[-6]]
    query = [row for row in rows if row["date"] == days[-1]]
    probabilities = tabular.tabicl(train, query, train + query)
    assert len(probabilities) == len(query) and all(0 <= p <= 1 for p in probabilities)
