"""The data of the daily HTML report (`libs/decision/page.py`): the session's top symbols, with their scores and buy
votes over the sessions up to it, from `vn_stock_rankings` and `vn_stock_decisions`."""

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise

from sqlalchemy import Connection, Text, cast, func, select

from libs.analysis.models import Timeframe
from libs.db.models import DecisionRecord, Price, Ranking
from libs.decision.measure import asks_top20_20
from libs.decision.models import Verdict

TOP = 40  # symbols, by the session's score
SESSIONS = 20  # trading sessions (dates of `vn_stock_prices`), the session last
# Deciders removed from the workflow whose stored rows stay, under every name they had: never a vote nor a decider.
# Kronos-base, dropped 2026-12-04 (PR #55); `NeoQuasar/Kronos-base` was its name until Phase 6 step 3.
RETIRED = ("NeoQuasar/Kronos-base-hit10_20", "NeoQuasar/Kronos-base")


@dataclass(frozen=True)
class Row:
    symbol: str
    scores: list[float]  # one per session; 0 when not scored (user, 2026-12-07)
    votes: list[int]  # deciders that answered buy to the 20-session question, one per session; 0 when none did


@dataclass(frozen=True)
class Grid:
    sessions: list[dt.date]  # oldest first, with or without a ranking
    rescored: set[dt.date]  # sessions scored with other weights than the session before
    rows: list[Row]  # highest score on the last session first


def grid(connection: Connection, session: dt.date, top: int = TOP, sessions: int = SESSIONS) -> Grid:
    """The grid of the `top` symbols of `session` over its last `sessions` trading sessions, ranked or not (user,
    2026-12-07): a session without a ranking scores 0. A session without ranking rows has no symbol."""
    daily = Ranking.timeframe == Timeframe.DAILY
    days = sorted(
        connection.scalars(
            select(Price.date).where(Price.date <= session).distinct().order_by(Price.date.desc()).limit(sessions)
        )
    )
    symbols = connection.scalars(
        select(Ranking.symbol)
        .where(daily, Ranking.date == session)
        .order_by(Ranking.score.desc().nulls_last(), Ranking.turnover.desc())
        .limit(top)
    ).all()
    scores = {
        (day, symbol): score
        for day, symbol, score in connection.execute(
            select(Ranking.date, Ranking.symbol, Ranking.score).where(
                daily, Ranking.date.in_(days), Ranking.symbol.in_(symbols)
            )
        )
    }
    # one set of weights per session: a rerun can leave rows of an older one (`Ranking`), so the highest as text wins
    # (jsonb prints its keys in one order, so equal weights print the same)
    weights = connection.execute(
        select(Ranking.date, func.max(cast(Ranking.meta, Text)))
        .where(daily, Ranking.date.in_(days))
        .group_by(Ranking.date)
        .order_by(Ranking.date)
    ).all()
    rescored = {day for (_, before), (day, meta) in pairwise(weights) if meta != before}
    # only the answers to the 20-session question (`measure.asks_top20_20`, as the decision report): the older ones
    # answered +3% in 5 sessions on other candidates
    votes = Counter(
        (day, symbol)
        for day, symbol, decider, name, version in connection.execute(
            select(
                DecisionRecord.date,
                DecisionRecord.symbol,
                DecisionRecord.decider,
                DecisionRecord.model_name,
                DecisionRecord.input["prompt_version"].as_integer(),
            ).where(
                DecisionRecord.date.in_(days),
                DecisionRecord.symbol.in_(symbols),
                DecisionRecord.decision == Verdict.BUY,
                DecisionRecord.model_name.not_in(RETIRED),
            )
        )
        if asks_top20_20(decider, name, version)
    )
    rows = [
        Row(
            symbol,
            [scores.get((day, symbol), 0.0) for day in days],
            [votes[day, symbol] for day in days],
        )
        for symbol in symbols
    ]
    return Grid(days, rescored, rows)
