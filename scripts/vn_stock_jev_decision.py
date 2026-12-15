"""Ask Jev (TypeSafe's decision model, through OpenRouter) buy or skip for each candidate of the day and store the
answers (Phase 2 step 4).

Usage: uv run python -m scripts.vn_stock_jev_decision [input_json]
Default: out/vn_stock_decision_input.json (what `vn_stock_decision_filter` wrote). Needs $DATABASE_URL and
$OPENROUTER_API_KEY (the LLM decider's key: Jev is reached through the same account). $DECISION_MODEL picks the
decision model (any model of the Decisions API, e.g. liquid/d1.3-ultra); unset or empty, Jev (`typesafe/jev-1.14`,
`libs/decision/jev.py`). Everything else is `scripts/vn_stock_llm_decision.py` with `JevDecider`: one call per
candidate, one upsert into `vn_stock_decisions`, counts only in the job summary and the log, any failure crashes the
run and nothing is stored.
Exit 0 = stored (or no candidate), anything else = crash.
"""

import os
import sys
from pathlib import Path

from sqlalchemy import Engine

from libs.decision.base import BaseDecider
from libs.decision.jev import MODEL, JevDecider
from libs.llm import OpenRouter
from libs.logger import Logger, LogxideLogger
from scripts import vn_stock_llm_decision

logger = LogxideLogger("vn_stock_jev_decision")


def main(
    input_json: Path = Path("out/vn_stock_decision_input.json"),
    engine: Engine | None = None,
    decider: BaseDecider | None = None,
    log: Logger = logger,
) -> int:
    if decider is None:  # an unset GitHub variable arrives as an empty string
        decider = JevDecider(OpenRouter(), os.environ.get("DECISION_MODEL") or MODEL)
    return vn_stock_llm_decision.main(input_json, engine, decider, log)


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:2])))
