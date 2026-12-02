"""Pick the day's candidates for the deciders (Phase 2). Reads the stored prices, writes nothing to the database.

Usage: uv run python -m scripts.vn_stock_decision_filter [analysis_json] [history_dir] [output_json]
Default: out/vn_stock_analysis.json + out/vn_stock_history (the artifacts of `vn_stock_analyze` and
`vn_stock_get_history`, both of the same run) -> out/vn_stock_decision_input.json. The day is the report's `as_of`; it
goes into the output as `session`. The output holds the symbols scored `MIN_SCORE` or more with their last bars (see
`libs/decision/candidates.py`), their entry setup and the score of each of their last 20 sessions, replayed from
`vn_stock_prices` (Phase 6 step 3, so needs $DATABASE_URL when there is a candidate); it is an empty list when nobody
reaches it. The job summary shows counts only.
Exit 0 = written, anything else = crash (a missing file, a history file missing for a candidate).
"""

import sys
from datetime import date
from pathlib import Path

from sqlalchemy import Engine

from libs.analysis.models import AnalysisReport
from libs.db import connect
from libs.decision import panel
from libs.decision.candidates import MIN_SCORE, build_input, write_input
from libs.indicators import TalibIndicators
from libs.logger import Logger, LogxideLogger, job_summary
from scripts.vn_holiday import off_reason

logger = LogxideLogger("vn_stock_decision_filter")


def working_day(day: date) -> bool:
    return off_reason(day) is None


def main(
    analysis_json: Path = Path("out/vn_stock_analysis.json"),
    history_dir: Path = Path("out/vn_stock_history"),
    output_json: Path = Path("out/vn_stock_decision_input.json"),
    engine: Engine | None = None,
    log: Logger = logger,
) -> int:
    """Filter the report into the decision input. Returns the exit code."""
    output_json.unlink(missing_ok=True)  # an older input must not pass for today's, whatever happens next
    report = AnalysisReport.model_validate_json(analysis_json.read_text(encoding="utf-8"))
    scores = {}
    if any(result.score is not None and result.score >= MIN_SCORE for result in report.symbols):
        prices = panel.load_prices(engine or connect())
        scores = panel.score_history(prices, report.as_of, working_day, TalibIndicators())
    data = build_input(report, history_dir, scores, is_working_day=working_day)
    write_input(data, output_json)
    scored = sum(result.score is not None for result in report.symbols)
    line = f"Decision input of {report.as_of}: {len(data.symbols)} of {scored} scored symbols at {MIN_SCORE} or more"
    job_summary(line + "\n")
    log.info("%s, written to %s", line, output_json)
    return 0


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:4])))
