"""What the six experimental decider scripts of Phase 2 step 5b share (`vn_stock_<model>_decision.py`): build the
decider of one configuration of `libs/decision/tabular.py` or `libs/decision/forecast.py` and run
`vn_stock_llm_decision.main` with it (read the input, decide, upsert, counts only in the job summary)."""

from pathlib import Path

from sqlalchemy import Engine

from libs.db import connect
from libs.decision import forecast, tabular
from libs.decision.base import BaseDecider
from libs.logger import Logger
from scripts import vn_stock_llm_decision
from scripts.vn_holiday import off_reason

INPUT = Path("out/vn_stock_decision_input.json")
HISTORY = Path("out/vn_stock_history")  # the `vn-stock-history` artifact


def tabular_decision(
    key: str, input_json: Path, engine: Engine | None, decider: BaseDecider | None, log: Logger
) -> int:
    """`key` of `tabular.MODELS`. Reads the stored prices (the panel) and stores the answers through `engine`."""
    engine = engine or connect()
    if decider is None:
        name, fit_predict = tabular.MODELS[key]
        decider = tabular.TabularDecider(
            name, fit_predict, lambda session: tabular.panel_rows(engine, session, lambda d: off_reason(d) is None)
        )
    return vn_stock_llm_decision.main(input_json, engine, decider, log)


def forecast_decision(
    key: str, input_json: Path, engine: Engine | None, decider: BaseDecider | None, log: Logger, history: Path = HISTORY
) -> int:
    """`key` of `forecast.MODELS`. Reads the bars of the run's history, no price from the database."""
    if decider is None:
        name, model = forecast.MODELS[key]
        decider = forecast.ForecastDecider(name, model, history)
    return vn_stock_llm_decision.main(input_json, engine, decider, log)
