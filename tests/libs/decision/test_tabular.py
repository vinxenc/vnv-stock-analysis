import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from libs.decision import panel, tabular
from libs.decision.models import Decider, Verdict
from libs.decision.outcome import HORIZON
from libs.decision.tabular import FEATURES, LABEL, TabularDecider
from tests.libs.decision.fakes import DAY
from tests.libs.decision.test_llm import Messages, candidates

SYMBOLS = ["HPG", "FPT", *(f"S{n:02d}" for n in range(28))]


def sessions(count: int, end: dt.date = DAY) -> list[dt.date]:
    days, day = [], end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= dt.timedelta(days=1)
    return days[::-1]


def fake_panel(count: int = 160, end: dt.date = DAY, seed: int = 0) -> list[dict]:
    """`count` sessions of SYMBOLS ending on `end`; the label follows the first input, so a model can learn it. Every
    row has a label, even the last HORIZON sessions: as if a late run found bars after them."""
    rng = np.random.default_rng(seed)
    rows = []
    for day in sessions(count, end):
        for symbol in SYMBOLS:
            x = rng.normal(size=len(FEATURES))
            x[3] = np.nan if rng.random() < 0.1 else x[3]
            row = {"date": day, "symbol": symbol, **dict(zip(FEATURES, x.tolist(), strict=True))}
            row[FEATURES[3]] = None if np.isnan(x[3]) else x[3]
            row[LABEL] = int(x[0] + rng.normal(scale=0.5) > 0.8)
            rows.append(row)
    return rows


class Recorder:
    """A fit-and-predict that keeps what it was given and answers 0.7 for every query row."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[dict], list[dict], list[dict]]] = []

    def __call__(self, train: list[dict], query: list[dict], universe: list[dict]) -> list[float]:
        self.calls.append((train, query, universe))
        return [0.7] * len(query)


def test_the_44_inputs_and_their_model_names() -> None:
    """The scoring table of 2026-12-03: the 21 of `panel.INPUTS`, the 14 of `EXTRA` and the 9 of the entry setup;
    other inputs, the same `-44` names (user, 2026-12-03)."""
    assert len(FEATURES) == len(set(FEATURES)) == 44
    assert FEATURES[-9:] == list(panel.SETUP)
    assert [name for name, _ in tabular.MODELS.values()] == [
        "sklearn/logistic-top20_20-44",
        "lightgbm/top20_20-44",
        "tabicl/v2-90-sessions-top20_20-44",
    ]


def test_the_training_rows_end_horizon_sessions_before_the_session(tmp_path: Path) -> None:
    rows = fake_panel() + fake_panel(3, DAY + dt.timedelta(days=7), seed=1)  # later sessions, labels known
    recorder = Recorder()
    log = Messages()
    decider = TabularDecider("fake/tabular", recorder, lambda _session: rows, log)
    decisions = decider.decide_all(DAY, candidates(tmp_path, "HPG", "FPT"))
    train, query, universe = recorder.calls[0]
    days = sessions(160)
    assert max(row["date"] for row in train) == days[-HORIZON - 2]  # HORIZON sessions between it and DAY
    assert {row["date"] for row in universe} == {*days[: -HORIZON - 1], DAY}  # no row after DAY, none in the gap
    assert [row["symbol"] for row in query] == ["HPG", "FPT"] and {row["date"] for row in query} == {DAY}
    assert (decider.kind, decider.model_name) == (Decider.TABULAR, "fake/tabular")
    hpg = decisions["HPG"]
    assert (hpg.decision, hpg.probability, hpg.reason) == (Verdict.BUY, 0.7, None)
    assert hpg.input["train_to"] == str(days[-HORIZON - 2]) and hpg.input["train_rows"] == len(train)
    assert set(hpg.input["row"]) == set(FEATURES)
    assert log[0].startswith("fake/tabular: ")


def test_a_candidate_not_in_the_panel_is_left_out(tmp_path: Path) -> None:
    rows = [row for row in fake_panel() if not (row["date"] == DAY and row["symbol"] == "FPT")]
    decisions = TabularDecider("fake/t", Recorder(), lambda _s: rows, Messages()).decide_all(
        DAY, candidates(tmp_path, "HPG", "FPT")
    )
    assert list(decisions) == ["HPG"]


@pytest.mark.parametrize("rows", [fake_panel(4), [r for r in fake_panel() if r["date"] != DAY]])
def test_candidates_without_a_training_row_or_a_panel_row_fail(tmp_path: Path, rows: list[dict]) -> None:
    recorder = Recorder()  # 4 sessions: none before the gap; or no row of DAY
    with pytest.raises(RuntimeError, match="candidates in the panel"):
        TabularDecider("fake/t", recorder, lambda _s: rows, Messages()).decide_all(DAY, candidates(tmp_path, "HPG"))
    assert recorder.calls == []


def test_no_candidate_decides_nothing() -> None:
    assert TabularDecider("fake/t", Recorder(), lambda _s: [], Messages()).decide_all(DAY, []) == {}


@pytest.mark.parametrize(("probability", "decision"), [(0.35, Verdict.BUY), (0.3499, Verdict.SKIP)])
def test_a_buy_from_the_shared_threshold(tmp_path: Path, probability: float, decision: Verdict) -> None:
    decider = TabularDecider("fake/t", lambda _t, q, _u: [probability] * len(q), lambda _s: fake_panel(), Messages())
    assert decider.decide_all(DAY, candidates(tmp_path, "HPG"))["HPG"].decision == decision


def test_zscore_is_per_session_and_a_missing_or_constant_input_is_zero() -> None:
    rows = [{"date": DAY, **dict.fromkeys(FEATURES, 1.0)} for _ in range(3)]
    rows[0][FEATURES[0]], rows[1][FEATURES[0]], rows[2][FEATURES[0]] = 1.0, 2.0, 3.0
    rows[0][FEATURES[1]] = None
    z = tabular.zscore(rows)
    assert z[id(rows[0])][0] == pytest.approx(-1) and z[id(rows[2])][0] == pytest.approx(1)
    assert z[id(rows[0])][1] == 0 and z[id(rows[1])][2] == 0  # missing; constant


@pytest.mark.parametrize("model", ["logistic", "lightgbm"])
def test_the_real_models_learn_a_planted_signal(model: str) -> None:
    rows = fake_panel(200)
    days = sessions(200)
    train = [row for row in rows if row["date"] < days[-HORIZON - 1]]
    query = [row for row in rows if row["date"] == DAY]
    probabilities = tabular.MODELS[model][1](train, query, train + query)
    assert all(0 <= p <= 1 for p in probabilities)
    signal = [row[FEATURES[0]] for row in query]
    if model == "logistic":  # LightGBM needs 300 rows a leaf: on this little data it may not split at all
        assert np.corrcoef(signal, probabilities)[0, 1] > 0.8


def test_inner_folds_are_the_last_three_months_with_the_gap() -> None:
    rows = fake_panel(200)
    folds = tabular.inner_folds(rows)
    assert len(folds) == 3
    for train, test in folds:
        first = min(row["date"] for row in test)
        gap = sorted({row["date"] for row in rows if max(r["date"] for r in train) < row["date"] < first})
        assert len(gap) == HORIZON  # as `walk_forward.split`: HORIZON sessions between training and test


@pytest.mark.parametrize("model", ["logistic", "lightgbm"])
def test_a_training_window_without_an_inner_fold_fails(model: str) -> None:
    rows = [row for row in fake_panel(200) if (row["date"].year, row["date"].month) == (DAY.year, 9)]  # one month
    with pytest.raises(RuntimeError, match="no inner fold"):
        tabular.MODELS[model][1](rows, rows[:2], rows)
