from pathlib import Path

import pytest
from sqlalchemy import Engine

from libs.decision.jev import MODEL
from libs.decision.models import Decider, Verdict
from scripts.vn_stock_jev_decision import main
from tests.scripts.test_vn_stock_llm_decision import FakeDecider, stored, write_candidates


def test_stores_the_answers_like_the_llm_decision(tmp_path: Path, engine: Engine) -> None:
    class FakeJev(FakeDecider):
        kind = Decider.DECISION_MODEL

    assert main(write_candidates(tmp_path, "HPG"), engine, FakeJev((Verdict.BUY, 0.62))) == 0
    assert [row[1:6] for row in stored(engine)] == [("HPG", "fake/model", "decision_model", "buy", 0.62)]


@pytest.mark.parametrize(("env", "model"), [(None, MODEL), ("", MODEL), ("liquid/d1.3-ultra", "liquid/d1.3-ultra")])
def test_the_default_decider_is_jev_on_openrouter(
    tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch, env: str | None, model: str
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "key")
    if env is None:
        monkeypatch.delenv("DECISION_MODEL", raising=False)
    else:
        monkeypatch.setenv("DECISION_MODEL", env)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main(write_candidates(tmp_path), engine) == 0  # no candidate: nothing is called
    assert "decision_model decisions of" in summary.read_text(encoding="utf-8")
    assert f"0 symbols decided by {model}, 0 buy" in summary.read_text(encoding="utf-8")
