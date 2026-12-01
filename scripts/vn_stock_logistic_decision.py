"""An experimental decider of Phase 2 step 5b (user, 2026-11-29): Phase 3's L2 logistic regression on `top20_20`, 35
inputs z-scored per session, buy when P(top20_20) >= 0.35 (`BUY_THRESHOLD`).

Usage: uv run --group tabular python -m scripts.vn_stock_logistic_decision [input_json]
Default: out/vn_stock_decision_input.json. Needs $DATABASE_URL (the panel is rebuilt from the stored prices up to the
session, and the answers stored). Configuration: `libs/decision/tabular.py`, `MODELS["logistic"]`, fixed in
docs/plans/phase-2-llm-decision.md, step 5b. Exit 0 = stored (or no candidate).
"""

import sys
from pathlib import Path

from sqlalchemy import Engine

from libs.decision.base import BaseDecider
from libs.logger import Logger, LogxideLogger
from scripts.model_decision import INPUT, tabular_decision

logger = LogxideLogger("vn_stock_logistic_decision")


def main(
    input_json: Path = INPUT, engine: Engine | None = None, decider: BaseDecider | None = None, log: Logger = logger
) -> int:
    return tabular_decision("logistic", input_json, engine, decider, log)


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:2])))
