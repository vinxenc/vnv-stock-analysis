import datetime as dt
from io import StringIO
from pathlib import Path

from sqlalchemy import Engine

from libs.db import upsert
from libs.db.models import DecisionRecord
from libs.decision.candidates import build_input, write_input
from scripts.vn_stock_decision_notify import main
from tests.libs.decision.fakes import DAY, report, result, write_history


def write_candidates(tmp_path: Path, *scores: tuple[str, float]) -> Path:
    """The input JSON with these (symbol, score), in this order, none filtered out."""
    history = tmp_path / "history"
    history.mkdir(exist_ok=True)
    for code, _ in scores:
        write_history(history, code)
    path = tmp_path / "input.json"
    write_input(build_input(report(*(result(code, score) for code, score in scores)), history, min_score=0), path)
    return path


def store(engine: Engine, *rows: tuple[dt.date, str, str, str, float]) -> None:
    with engine.begin() as connection:
        upsert(
            connection,
            DecisionRecord,
            [
                {"date": day, "symbol": symbol, "model_name": model, "decider": "llm", "decision": decision}
                | {"probability": probability, "input": {}}
                for day, symbol, model, decision, probability in rows
            ],
        )


def run(path: Path, engine: Engine) -> list[str]:
    out = StringIO()
    assert main(path, engine, out) == 0
    return out.getvalue().splitlines()


def test_prints_candidates_by_score_with_every_decider(tmp_path: Path, engine: Engine) -> None:
    path = write_candidates(tmp_path, ("FPT", 45), ("HPG", 71.5), ("VCB", 30), ("SSI", 40))
    store(
        engine,
        (DAY, "HPG", "b/model", "buy", 0.62),
        (DAY, "HPG", "a/model", "skip", 0.2),
        (DAY, "FPT", "a/model", "buy", 0.555),
        (DAY, "VCB", "a/model", "buy", 0.9),  # under 40: not printed
        (DAY - dt.timedelta(days=1), "SSI", "c/model", "buy", 0.7),  # another session: ignored
    )
    assert run(path, engine) == [
        "date,symbol,score,a/model,b/model",
        "2026-11-10,HPG,71.5,skip 0.20,buy 0.62",
        "2026-11-10,FPT,45.0,buy 0.56,—",
        "2026-11-10,SSI,40.0,—,—",
    ]


def test_no_candidate_prints_nothing(tmp_path: Path, engine: Engine) -> None:
    assert run(write_candidates(tmp_path, ("VCB", 39.9)), engine) == []
