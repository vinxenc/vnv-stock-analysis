import datetime as dt
import json
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from libs.decision import band
from libs.decision.outcome import HORIZON
from scripts.vn_stock_decision_report import _CHANGES, main
from tests.libs.decision.test_outcome import FIRST, bars

# 45 weekdays from 2026-09-07, none a public holiday: a decision on the first has a complete period
S = [day for day in (FIRST + dt.timedelta(days=n) for n in range(70)) if day.weekday() < 5][:45]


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
    """A to F gain 0.1% to 0.6% a session: F alone is top20_20, and hit10_20 (+12.7% in 20 sessions)."""
    bars(engine, "MARKET", dict.fromkeys(S, 10.0), volume=1)
    for n, symbol in enumerate("ABCDEF", start=1):
        bars(engine, symbol, {day: 10.0 * (1 + n / 1000) ** k for k, day in enumerate(S)})
    candidate = {"score": 55.0, "entry_setup": True, "setup": {}}
    answer(engine, "F", "x/llm", "llm", 0.6, {"prompt_version": 4, "candidate": candidate})
    answer(engine, "A", "x/llm", "llm", 0.2, {"prompt_version": 4, "candidate": {**candidate, "entry_setup": False}})
    answer(engine, "A", "old/llm", "llm", 0.9, {"prompt_version": 3, "candidate": candidate})  # the 5-session question
    answer(engine, "F", "amazon/chronos-2-hit10_20", "forecast", 0.5, {"close": 10.0, "quantiles_20": {"0.5": 11.0}})
    return engine


def test_writes_the_report_of_the_answers_to_the_20_session_question(decided: Engine, tmp_path: Path) -> None:
    out = tmp_path / "out" / "report.md"
    logged: list[str] = []

    class Log:
        def info(self, msg: str, *args: object) -> None:
            logged.append(msg % args)

    assert main(out, decided, Log(), start=S[0]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert "2 candidate rows with an outcome, 1 sessions." in lines[2]
    assert "| buy: x/llm v4 (H4) | 1 | 1 | 100.0% | 16.7% | +83.3% | — | — (0) | — (0) |" in lines  # base: 1 of 6
    assert "| entry_setup (H2) | 1 | 1 | 100.0% | 16.7% | +83.3% | — | — (0) | — (0) |" in lines
    assert "| amazon/chronos-2-hit10_20 | hit10_20 | 1 | 0.250 | 0.5: 1, 0.50, 100.0% |" in lines
    # median +10% against a move of +12.7% (1.006 ** 20 - 1): MAE 2.71%, the random walk's 12.71%
    assert "| amazon/chronos-2-hit10_20 | 1 | 0 | 0 | — | — | 100.0% | 100.0% | 2.71% | 12.71% | yes |" in lines
    assert not any("old/llm" in line for line in lines)
    assert len(S) >= 2 * HORIZON + 1
    assert logged == [f"3 answers to the 20-session question, 3 with an outcome: {out}"]
    assert main(out, decided, Log()) == 0  # from FORWARD_START (2026-12-04): the September answers are left out
    assert logged[-1] == f"0 answers to the 20-session question, 0 with an outcome: {out}"


def test_the_index_takes_a_change_only_from_the_session_just_before(engine: Engine) -> None:
    bars(engine, "AAA", {S[0]: 10.0, S[1]: 10.1, S[2]: 10.2})  # +1%, then +0.99%
    bars(engine, "GAP", {S[0]: 10.0, S[2]: 10.5})  # +5% over two sessions (it misses S[1]): not a one-day change
    with engine.connect() as connection:
        changes = dict(connection.execute(_CHANGES, band.sql_params()).all())
    assert changes == {S[0]: 0, S[1]: pytest.approx(0.01), S[2]: pytest.approx(10.2 / 10.1 - 1)}
