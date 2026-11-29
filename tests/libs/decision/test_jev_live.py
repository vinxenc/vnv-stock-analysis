"""One paid call to the real API, with $OPENROUTER_API_KEY set:
`uv run pytest -m live --no-cov -s tests/libs/decision/test_jev_live.py`."""

from pathlib import Path

import pytest

from libs.decision.candidates import build_input
from libs.decision.jev import JevDecider
from libs.llm import OpenRouter
from tests.libs.decision.fakes import DAY, report, result, write_history

pytestmark = pytest.mark.live


def test_live_one_symbol(tmp_path: Path) -> None:
    write_history(tmp_path, "HPG")
    candidates = build_input(report(result("HPG", 71.5)), tmp_path).symbols
    decision = JevDecider(OpenRouter()).decide_all(DAY, candidates)["HPG"]
    assert 0 <= decision.probability <= 1
    print(decision.decision, decision.probability, decision.input["answered_by"])
