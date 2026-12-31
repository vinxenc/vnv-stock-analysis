"""The measure of the deciders on `top20_20` (Phase 2 step 9, Phase 6 step 5): per decider against each session's base
rate and the baselines, split by regime, and the calibration of each probability against its own event
(`libs/decision/measure.py` says how each number is made), and the forecast deciders' rank IC and step-20 MAE against
the random walk (Phase 4's go rule).

Usage: uv run python -m scripts.vn_stock_decision_report [out/vn_stock_decision_report.md]
Needs $DATABASE_URL. Reads only. Run it locally, not in a workflow: the report names symbols and the repository's logs
are public. The log shows counts only.
Exit 0 = written, anything else = crash.
"""

import datetime as dt
import sys
from pathlib import Path

from sqlalchemy import Engine, text

from libs.db import connect
from libs.decision import band
from libs.decision.measure import Answer, Setup, asks_top20_20, regimes, report
from libs.decision.outcome import universe_labels
from libs.logger import Logger, LogxideLogger
from scripts.vn_holiday import off_reason

OUT = Path("out/vn_stock_decision_report.md")
# The forward test of H1 to H4 restarted on the score of 2026-12-03 and `MIN_SCORE` 30 (user, 2026-12-04): an answer
# before this session is to the old candidates, and is left out
FORWARD_START = dt.date(2026, 12, 4)
logger = LogxideLogger("vn_stock_decision_report")

_ANSWERS = text("""
SELECT date, symbol, model_name, decider, decision, probability, (input->>'prompt_version')::int AS prompt_version,
    input->'candidate'->'score' AS score, input->'candidate'->'entry_setup' AS entry_setup,
    input->'candidate'->'setup' AS setup,
    (input->'quantiles_20'->>'0.5')::float8 / (input->>'close')::float8 - 1 AS median
FROM vn_stock_decisions WHERE date >= :start
""")
# The equal-weight index's daily change: the mean one-day change of every stored symbol, within the band (beyond it
# is an ex-rights date on adjusted prices), and only from the session just before: a symbol that misses one has a
# move of several sessions, which is no one-day change (PR #51 review).
_CHANGES = text(f"""
WITH sessions AS (
    SELECT date, row_number() OVER (ORDER BY date) AS n FROM (SELECT DISTINCT date FROM vn_stock_prices) AS dates
),
changes AS (
    SELECT date, n, lag(n) OVER (PARTITION BY symbol ORDER BY date) AS before,
        close / lag(close) OVER (PARTITION BY symbol ORDER BY date) - 1 AS change,
        {band.MAX_MOVE_SQL} AS max_move
    FROM vn_stock_prices JOIN sessions USING (date)
)
SELECT date, coalesce(avg(change) FILTER (WHERE before = n - 1 AND abs(change) <= max_move), 0) AS change
FROM changes GROUP BY date ORDER BY date
""")


def main(out: Path = OUT, engine: Engine | None = None, log: Logger = logger, start: dt.date = FORWARD_START) -> int:
    """Write the report of the answers from `start` on. Returns the exit code."""
    with (engine or connect()).connect() as connection:
        universe = universe_labels(connection, lambda day: off_reason(day) is None)
        rows = connection.execute(_ANSWERS, {"start": start}).all()
        changes = [(day, float(change)) for day, change in connection.execute(_CHANGES, band.sql_params())]
    asked = [row for row in rows if asks_top20_20(row.decider, row.model_name, row.prompt_version)]
    answers = [
        Answer(
            session=row.date,
            symbol=row.symbol,
            key=row.model_name + (f" v{row.prompt_version}" if row.prompt_version is not None else ""),
            forecast=row.decider == "forecast",
            probability=row.probability,
            buy=row.decision == "buy",
            hit=universe[row.date, row.symbol].hit,
            hit10_20=universe[row.date, row.symbol].hit10_20,
            return_20=universe[row.date, row.symbol].return_20,
            move_20=universe[row.date, row.symbol].move_20,
            median=row.median,
        )
        for row in asked
        if (row.date, row.symbol) in universe
    ]
    setups: dict = {}
    for row in asked:
        if row.setup is not None:
            setups.setdefault((row.date, row.symbol), Setup(row.score, row.entry_setup, row.setup))
    sessions = [day for day, _ in changes]
    out.parent.mkdir(parents=True, exist_ok=True)
    anchor = min((row.date for row in asked), default=dt.date.min)  # no answer: the report says so before using it
    out.write_text(report(answers, universe, setups, sessions, regimes(changes), anchor), encoding="utf-8")
    log.info("%d answers to the 20-session question, %d with an outcome: %s", len(asked), len(answers), out)
    return 0


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:2])))
