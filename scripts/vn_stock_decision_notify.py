"""Print the day's candidates with every decider's answer as CSV (Phase 2 step 7, before Telegram).

Usage: uv run python -m scripts.vn_stock_decision_notify [input_json]
Default: out/vn_stock_decision_input.json (what `vn_stock_decision_filter` wrote). Needs $DATABASE_URL.
One row per candidate scored `MIN_SCORE` or more, highest score first, then one column per decider (`model_name`)
that has a row in `vn_stock_decisions` for the session: `buy 0.62`, or `—` when it has none for that symbol (it
failed on it or did not run). No candidate: nothing is printed.
Not sent to Telegram yet, and not wired into the workflow: the job log is public, and this prints the decisions.
Exit 0 = printed (or no candidate), anything else = crash.
"""

import csv
import sys
from pathlib import Path
from typing import TextIO

from sqlalchemy import Engine, select

from libs.db import connect
from libs.db.models import DecisionRecord
from libs.decision.candidates import MIN_SCORE, read_input

MISSING = "—"


def main(
    input_json: Path = Path("out/vn_stock_decision_input.json"),
    engine: Engine | None = None,
    out: TextIO = sys.stdout,
) -> int:
    """Print the candidates of the input with their decisions. Returns the exit code."""
    data = read_input(input_json)
    candidates = sorted((c for c in data.symbols if (c.score or 0) >= MIN_SCORE), key=lambda c: -c.score)
    if not candidates:
        return 0
    query = select(
        DecisionRecord.symbol, DecisionRecord.model_name, DecisionRecord.decision, DecisionRecord.probability
    )
    query = query.where(DecisionRecord.date == data.session)
    with (engine or connect()).connect() as connection:
        answers = {
            (symbol, model): f"{decision} {probability:.2f}"
            for symbol, model, decision, probability in connection.execute(query)
        }
    models = sorted({model for _, model in answers})
    writer = csv.writer(out)
    writer.writerow(["date", "symbol", "score", *models])
    for c in candidates:
        writer.writerow(
            [data.session, c.symbol, f"{c.score:.1f}", *(answers.get((c.symbol, m), MISSING) for m in models)]
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:2])))
