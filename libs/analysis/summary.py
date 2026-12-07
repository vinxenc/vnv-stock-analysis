"""The ranked report as a markdown table (the GitHub job summary), and the score's colour band shared by every
report."""

from libs.analysis.models import AnalysisReport, SymbolResult, Theme

# Lower bound of each band, highest first, with its mark (user, 2026-11-30, Phase 6 step 4; split by 10 under 60 on
# 2026-12-07, the colours of the HTML report). The messages are plain text, so a band is an emoji. No band uses 🟢, the
# buy-call mark; light and dark green are 🟩 and 🌲, which read apart; 🟠 and 🟤 stand for light and dark brick.
BANDS = (
    (80, "🟣"),
    (70, "🌲"),
    (60, "🟩"),
    (50, "🟡"),
    (40, "🟠"),
    (30, "🟤"),
    (20, "🔴"),
    (float("-inf"), "🔵"),
)
LEGEND = "Màu điểm: 🟣 ≥80 · 🌲 70–80 · 🟩 60–70 · 🟡 50–60 · 🟠 40–50 · 🟤 30–40 · 🔴 20–30 · 🔵 <20"


def band(score: float) -> str:
    """The mark of the band the score is in; a lower bound belongs to the band it starts."""
    return next(mark for floor, mark in BANDS if score >= floor)


def scored(score: float | None) -> str:
    """The score with its band, as every report prints it: the band of the printed number (79.96 prints 🟣 80.0)."""
    return "n/a" if score is None else f"{band(round(score, 1))} {score:.1f}"


def _title(theme: Theme) -> str:
    return theme.value.replace("_", " ").capitalize()


def _row(rank: int, result: SymbolResult) -> str:
    cells = [str(rank), result.symbol, scored(result.score), f"{result.coverage:.0f}"]
    cells += [f"{result.themes[theme]:.1f}" for theme in Theme]
    cells.append(", ".join(flag.value for flag in result.flags))
    return "| " + " | ".join(cells) + " |"


def render(report: AnalysisReport) -> str:
    """A header line (session, counts, sources) and one row per symbol in rank order. For reference only."""
    header = ["#", "Symbol", "Score", "Coverage"] + [_title(theme) for theme in Theme] + ["Flags"]
    scored = sum(result.score is not None for result in report.symbols)
    flagged = sum(bool(result.flags) for result in report.symbols)
    lines = [
        f"## VN stock screening score, session {report.as_of}",
        "",
        f"{len(report.symbols)} of {report.universe_size} symbols shortlisted: {scored} scored, "
        f"{len(report.symbols) - scored} with insufficient data, {flagged} flagged. "
        f"Sources: {', '.join(report.sources)}. A screening score, not a recommendation.",
        "",
        "| " + " | ".join(header) + " |",
        "|" + "|".join(["---"] * len(header)) + "|",
    ]
    lines += [_row(rank, result) for rank, result in enumerate(report.symbols, start=1)]
    return "\n".join(lines) + "\n"
