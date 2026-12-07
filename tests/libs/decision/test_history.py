import datetime as dt

from sqlalchemy import Engine

from libs.db import upsert
from libs.db.models import DecisionRecord, Price, Ranking
from libs.decision.history import RETIRED, grid

D1, D2, D3 = dt.date(2026, 12, 2), dt.date(2026, 12, 3), dt.date(2026, 12, 4)
OLD, NEW = {"weights": [1]}, {"weights": [2]}


def trade(engine: Engine, *days: dt.date) -> None:
    """One bar on each day: the trading sessions."""
    with engine.begin() as connection:
        upsert(
            connection,
            Price,
            [
                {"symbol": "VNM", "date": day, "source": "test", "unit": "thousand VND", "volume": 1}
                | dict.fromkeys(("open", "high", "low", "close"), 10.0)
                for day in days
            ],
        )


def rank(engine: Engine, *rows: tuple[dt.date, str, float, dict]) -> None:
    with engine.begin() as connection:
        upsert(
            connection,
            Ranking,
            [
                {"date": day, "timeframe": "daily", "symbol": symbol, "score": score, "coverage": 100}
                | {"turnover": 7e6, "themes": {}, "flags": [], "indicators": [], "metadata": weights}
                for day, symbol, score, weights in rows
            ],
        )


def decide(engine: Engine, *rows: tuple[dt.date, str, str, str], version: int = 4) -> None:
    """LLM answers, by default of the first prompt of the 20-session question."""
    with engine.begin() as connection:
        upsert(
            connection,
            DecisionRecord,
            [
                {"date": day, "symbol": symbol, "model_name": model, "decider": "llm", "decision": decision}
                | {"probability": 0.5, "input": {"prompt_version": version}}
                for day, symbol, model, decision in rows
            ],
        )


def test_the_top_symbols_of_the_session_with_their_scores_and_votes_over_the_last_sessions(engine: Engine) -> None:
    trade(engine, D1, D2, D3, dt.date(2026, 12, 5))
    rank(
        engine,
        (D1, "HPG", 50, OLD),
        (D2, "HPG", 60, NEW),
        (D2, "FPT", 40, NEW),
        (D3, "HPG", 70, NEW),
        (D3, "FPT", 80, NEW),
        (D3, "SSI", 10, NEW),
        (dt.date(2026, 12, 5), "HPG", 99, NEW),  # after the session: left out
    )
    decide(
        engine,
        (D3, "FPT", "a/m", "buy"),
        (D3, "FPT", "b/m", "skip"),
        (D3, "FPT", RETIRED[0], "buy"),  # never counted, under any of its names
        (D2, "FPT", RETIRED[1], "buy"),
        (D2, "FPT", "a/m", "skip"),
        (D3, "SSI", "a/m", "buy"),  # not in the top 2
    )
    decide(engine, (D2, "FPT", "c/m", "buy"), version=3)  # the 5-session question: not counted
    with engine.connect() as connection:
        result = grid(connection, D3, top=2, sessions=2)
    assert result.sessions == [D2, D3]
    assert result.rescored == set()  # D1, where the weights change, is out of the window
    assert [row.symbol for row in result.rows] == ["FPT", "HPG"]
    fpt, hpg = result.rows
    assert fpt.scores == [40, 80] and hpg.scores == [60, 70]
    assert fpt.votes == [0, 1] and hpg.votes == [0, 0]  # no buy and no answer both count 0


def test_a_session_scored_with_other_weights_is_marked(engine: Engine) -> None:
    trade(engine, D1, D2, D3)
    rank(engine, (D1, "HPG", 50, OLD), (D2, "HPG", 60, NEW), (D3, "HPG", 70, NEW), (D3, "FPT", 20, NEW))
    with engine.connect() as connection:
        result = grid(connection, D3)
    assert result.sessions == [D1, D2, D3]
    assert result.rescored == {D2}
    assert result.rows[1].scores == [0, 0, 20]  # not scored: 0


def test_a_session_with_rows_of_two_weights_counts_one(engine: Engine) -> None:
    """A rerun can leave rows of an older scoring: each session keeps one set, so D3 is not marked as well."""
    trade(engine, D1, D2, D3)
    rank(engine, (D1, "HPG", 50, OLD), (D2, "HPG", 60, NEW), (D2, "FPT", 40, OLD), (D3, "HPG", 70, NEW))
    with engine.connect() as connection:
        assert grid(connection, D3).rescored == {D2}


def test_a_trading_session_without_ranking_scores_0(engine: Engine) -> None:
    trade(engine, D1, D2, D3)
    rank(engine, (D1, "HPG", 50, OLD), (D3, "HPG", 70, NEW))
    with engine.connect() as connection:
        result = grid(connection, D3)
    assert result.sessions == [D1, D2, D3]
    assert result.rows[0].scores == [50, 0, 70]
    assert result.rescored == {D3}  # against the last ranked session


def test_a_session_without_ranking_has_no_symbol(engine: Engine) -> None:
    trade(engine, D2, D3)
    with engine.connect() as connection:
        result = grid(connection, D3)
    assert result.sessions == [D2, D3] and result.rows == []
