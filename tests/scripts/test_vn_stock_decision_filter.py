from pathlib import Path

import pytest
from sqlalchemy import Engine

from libs.analysis.models import AnalysisReport
from libs.decision.candidates import read_input
from scripts.vn_stock_decision_filter import main
from tests.libs.decision.fakes import DAY, report, result, write_history


def setup(tmp_path: Path, analysis: AnalysisReport) -> tuple[Path, Path, Path]:
    """The two artifacts of the run (analysis JSON and history directory) and where the output goes."""
    analysis_json = tmp_path / "vn_stock_analysis.json"
    analysis_json.write_text(analysis.model_dump_json(), encoding="utf-8")
    history = tmp_path / "history"
    history.mkdir()
    for symbol in analysis.symbols:
        write_history(history, symbol.symbol)
    return analysis_json, history, tmp_path / "out" / "input.json"


def test_writes_the_candidates_of_the_reports_session(tmp_path: Path, engine: Engine) -> None:
    """No stored price: the score history is unknown (`panel.score_history` is tested on stored prices)."""
    analysis_json, history, output = setup(tmp_path, report(result("HPG", 71.5), result("AAM", 39.9)))
    assert main(analysis_json, history, output, engine) == 0
    data = read_input(output)
    assert data.session == DAY
    assert [candidate.symbol for candidate in data.symbols] == ["HPG"]
    assert data.symbols[0].scores == [None] * 19 + [71.5]  # the last is the report's score
    assert data.symbols[0].score_trend.trend is None


def test_a_candidate_without_a_history_file_is_a_crash_and_leaves_no_older_output(
    tmp_path: Path, engine: Engine
) -> None:
    analysis_json, history, output = setup(tmp_path, report(result("HPG", 71.5)))
    (history / "HPG.json").unlink()
    output.parent.mkdir()
    output.write_text("an older input", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        main(analysis_json, history, output, engine)
    assert not output.exists()


def test_nobody_at_the_minimum_writes_an_empty_list_without_the_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    analysis_json, history, output = setup(tmp_path, report(result("AAM", 12)))
    assert main(analysis_json, history, output) == 0
    assert read_input(output).symbols == []


def test_the_job_summary_shows_counts_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: Engine) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    analysis_json, history, output = setup(tmp_path, report(result("HPG", 71.5), result("AAM", 12)))
    main(analysis_json, history, output, engine)
    text = summary.read_text(encoding="utf-8")
    assert "1 of 2 scored symbols at 40 or more" in text
    assert "HPG" not in text
