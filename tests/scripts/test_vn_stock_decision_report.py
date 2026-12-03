import json
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from scripts.vn_stock_decision_report import main
from tests.libs.decision.test_outcome import S, bars, stock


def answer(engine: Engine, symbol: str, model: str, decider: str, probability: float, extra: dict) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO vn_stock_decisions (date, symbol, model_name, decider, decision, probability, input)"
                " VALUES (:day, :symbol, :model, :decider, :decision, :probability, CAST(:input AS jsonb))"
            ),
            {
                "day": S[0],
                "symbol": symbol,
                "model": model,
                "decider": decider,
                "decision": "buy" if probability >= 0.35 else "skip",
                "probability": probability,
                "input": json.dumps(extra),
            },
        )


@pytest.fixture
def decided(engine: Engine) -> Engine:
    """A to F gain +1% to +6% over 20 sessions on S, real weekdays without a holiday: F alone is top20_20."""
    bars(engine, "MARKET", dict.fromkeys(S, 10.0), volume=1)
    for n, symbol in enumerate("ABCDEF", start=1):
        stock(engine, symbol, 10.0, 10.0 + n / 10)
    candidate = {"score": 55.0, "entry_setup": True, "setup": {}}
    answer(engine, "F", "x/llm", "llm", 0.6, {"prompt_version": 4, "candidate": candidate})
    answer(engine, "A", "x/llm", "llm", 0.2, {"prompt_version": 4, "candidate": {**candidate, "entry_setup": False}})
    answer(engine, "A", "old/llm", "llm", 0.9, {"prompt_version": 3, "candidate": candidate})  # the 5-session question
    answer(engine, "F", "amazon/chronos-2-hit10_20", "forecast", 0.5, {})
    return engine


def test_writes_the_report_of_the_answers_to_the_20_session_question(decided: Engine, tmp_path: Path) -> None:
    out = tmp_path / "out" / "report.md"
    logged: list[str] = []

    class Log:
        def info(self, msg: str, *args: object) -> None:
            logged.append(msg % args)

    assert main(out, decided, Log()) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert "2 candidate rows with an outcome, 1 sessions." in lines[2]
    assert "| buy: x/llm v4 (H4) | 1 | 1 | 100.0% | 16.7% | +83.3% | — | — (0) | — (0) |" in lines  # base: 1 of 6
    assert "| entry_setup (H2) | 1 | 1 | 100.0% | 16.7% | +83.3% | — | — (0) | — (0) |" in lines
    assert "| amazon/chronos-2-hit10_20 | hit10_20 | 1 | 0.250 | 0.5: 1, 0.50, 0.0% |" in lines  # +6% < +10%
    assert not any("old/llm" in line for line in lines)
    assert logged == [f"3 answers to the 20-session question, 3 with an outcome: {out}"]
