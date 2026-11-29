import importlib
from pathlib import Path

import pytest
from sqlalchemy import Engine

from libs.decision import forecast, tabular
from libs.decision.models import Decider, Verdict
from tests.scripts.test_vn_stock_llm_decision import FakeDecider, stored, write_candidates

SCRIPTS = {
    "logistic": tabular,
    "lightgbm": tabular,
    "tabicl": tabular,
    "chronos": forecast,
    "tirex": forecast,
    "kronos": forecast,
}


def script(key: str):  # noqa: ANN201
    return importlib.import_module(f"scripts.vn_stock_{key}_decision")


@pytest.mark.parametrize("key", SCRIPTS)
def test_each_script_stores_its_deciders_answers(key: str, tmp_path: Path, engine: Engine) -> None:
    class Fake(FakeDecider):
        kind = Decider.FORECAST if SCRIPTS[key] is forecast else Decider.TABULAR

    assert script(key).main(write_candidates(tmp_path, "HPG"), engine, Fake((Verdict.BUY, 0.62))) == 0
    assert [row[1:5] for row in stored(engine)] == [("HPG", "fake/model", Fake.kind.value, "buy")]


@pytest.mark.parametrize("key", SCRIPTS)
def test_the_default_decider_is_the_configuration_of_its_key(
    key: str, tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert script(key).main(write_candidates(tmp_path), engine) == 0  # no candidate: no model is loaded
    name = SCRIPTS[key].MODELS[key][0]
    assert f"0 symbols decided by {name}, 0 buy" in summary.read_text(encoding="utf-8")


def test_a_tabular_decider_on_an_empty_price_table_fails_and_stores_nothing(tmp_path: Path, engine: Engine) -> None:
    with pytest.raises(RuntimeError, match="0 candidates in the panel"):
        script("logistic").main(write_candidates(tmp_path, "HPG"), engine)  # no panel: no row, no fit
    assert stored(engine) == []
