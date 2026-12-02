"""An experimental decider of Phase 2 step 5b (user, 2026-11-29): Kronos-base's sampled paths of the next 20 bars
(vendored, `libs/vendor/kronos/`), buy when P(+10% in 20 sessions) >= 0.35 (`BUY_THRESHOLD`).

Usage: uv run --group forecast python -m scripts.vn_stock_kronos_decision [input_json]
Default: out/vn_stock_decision_input.json. Needs $DATABASE_URL (to store the answers) and the history in
out/vn_stock_history/ (the `vn-stock-history` artifact). Configuration: `libs/decision/forecast.py`, `MODELS["kronos"]`,
fixed in docs/plans/phase-2-llm-decision.md, step 5b. Exit 0 = stored (or no candidate).
"""

import sys
from pathlib import Path

from sqlalchemy import Engine

from libs.decision.base import BaseDecider
from libs.logger import Logger, LogxideLogger
from scripts.model_decision import INPUT, forecast_decision

logger = LogxideLogger("vn_stock_kronos_decision")


def main(
    input_json: Path = INPUT, engine: Engine | None = None, decider: BaseDecider | None = None, log: Logger = logger
) -> int:
    return forecast_decision("kronos", input_json, engine, decider, log)


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:2])))
