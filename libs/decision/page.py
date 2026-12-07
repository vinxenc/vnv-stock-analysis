"""The daily HTML report (docs/plans/daily-html-report.md): two tables over the same symbols and sessions, the scores
coloured by band and the buy votes as bars. One self-contained page: inline CSS, no script, nothing loaded from the
web, so it opens offline on a phone. Building it needs no database: the caller gives the grid (`history.grid`)."""

from html import escape

from libs.analysis.summary import BANDS, band
from libs.decision.history import Grid
from libs.decision.report import FOOTER

INK, WHITE = "#1b1b1b", "#fff"
# (background, text) of each band of the messages (user, 2026-12-07)
COLOURS = {
    "🟣": ("#a99cf5", INK),
    "🌲": ("#2fa84f", INK),
    "🟩": ("#a8d48a", INK),
    "🟡": ("#fde7a6", INK),
    "🟠": ("#f4b39b", INK),  # light brick
    "🟤": ("#c0583f", WHITE),  # dark brick
    "🔴": ("#9b1c1c", WHITE),  # dark red
    "🔵": ("#6cb8f6", INK),
}
GREENS = ("#cfe9c6", "#a8d48a", "#7cc06a", "#4fae4f", "#2f9a3f", "#1f7f33", "#14652a")  # by buy votes
TREND_SESSIONS = 5  # the session's score against the mean of this many sessions before it
TREND_POINTS = 3  # the change that earns an arrow
CHART = "https://www.tradingview.com/chart/?symbol=HOSE:{symbol}"

CSS = """
*{box-sizing:border-box}
body{margin:0;padding:16px;font:14px/1.4 -apple-system,"Segoe UI",Roboto,sans-serif;color:#1b1b1b;background:#f6f5fb}
h1{font-size:18px;margin:0 0 4px}h2{font-size:16px;margin:24px 0 8px}p{margin:4px 0 8px;color:#555;font-size:12px}
.wrap{overflow-x:auto;border-radius:10px;box-shadow:0 1px 3px rgba(0,0,0,.12);background:#fff}
table{border-collapse:collapse;white-space:nowrap}
th{background:#6a4bd8;color:#fff;font-weight:600;padding:10px 6px;font-size:12px}
td{padding:7px 6px;text-align:center;border-bottom:1px solid #ecebf3}
td.c{border:1px solid rgba(255,255,255,.55);min-width:40px;font-variant-numeric:tabular-nums}
td.e{background:#fafafa;border:1px solid #f0f0f0}
td.v{font-size:10px;letter-spacing:-1px}
.l{text-align:left}.b{font-weight:700}
th:nth-child(-n+2),td:nth-child(-n+2){position:sticky;z-index:1}td:nth-child(-n+2){background:#fff}
th:nth-child(1),td:nth-child(1){left:0;min-width:36px}th:nth-child(2),td:nth-child(2){left:36px;min-width:56px}
.cut{border-left:3px solid #6a4bd8!important}
.up{color:#2fa84f}.down{color:#e5484d}.flat{color:#e6b800}a{color:#6a4bd8;text-decoration:none}
.chip{display:inline-block;padding:2px 8px;border-radius:4px;margin-right:4px}
footer{margin-top:16px;font-size:12px;color:#777}
"""


def legend() -> str:
    """One chip per band, labelled from `BANDS` (≥80, 70–80, ..., <20)."""
    chips, ceiling = [], None
    for floor, mark in BANDS:
        background, text = COLOURS[mark]
        label = f"≥{floor}" if ceiling is None else f"<{ceiling}" if floor == float("-inf") else f"{floor}–{ceiling}"
        chips.append(f'<span class="chip" style="background:{background};color:{text}">{escape(label)}</span>')
        ceiling = floor
    return "".join(chips)


def trend(scores: list[float]) -> str:
    """▲ / ▼ when the last score is `TREND_POINTS` above / below the mean of the `TREND_SESSIONS` scores before it,
    — otherwise or without them."""
    *before, last = scores
    past = before[-TREND_SESSIONS:]
    change = last - sum(past) / len(past) if past else 0.0
    if change >= TREND_POINTS:
        return '<span class="up">▲</span>'
    if change <= -TREND_POINTS:
        return '<span class="down">▼</span>'
    return '<span class="flat">—</span>'


def score_cell(score: float, cut: str) -> str:
    """The score in the band the messages give it (`summary.scored`: the band of the score to one decimal), printed
    without its decimal: 59.6 prints 59 in yellow, as the message's 🟡 59.6; 79.96 prints 80 in purple."""
    tenth = round(score, 1)
    background, text = COLOURS[band(tenth)]
    return f'<td class="c{cut}" style="background:{background};color:{text}">{int(tenth)}</td>'


def vote_cell(buys: int, cut: str) -> str:
    """One bar per buy, darker with more; no bar when no decider answered buy."""
    if not buys:
        return f'<td class="e{cut}"></td>'
    style = f"background:{GREENS[min(buys, len(GREENS)) - 1]};color:{WHITE if buys >= 4 else INK}"
    return f'<td class="c v{cut}" style="{style}">{"▮" * buys}</td>'


def table(grid: Grid, cells: list[list[str]]) -> str:
    """The shared columns (STT, symbol, trend, chart link) then one cell per session, given per row."""
    days = "".join(f"<th{' class=cut' if day in grid.rescored else ''}>{day:%d/%m}</th>" for day in grid.sessions)
    head = f'<tr><th>STT</th><th class="l">Mã</th><th></th><th></th>{days}</tr>'
    body = "".join(
        f'<tr><td>{rank}</td><td class="l b">{escape(row.symbol)}</td><td>{trend(row.scores)}</td>'
        f'<td><a href="{escape(CHART.format(symbol=row.symbol))}" target="_blank" rel="noopener">↗</a></td>'
        f"{''.join(mine)}</tr>"
        for rank, (row, mine) in enumerate(zip(grid.rows, cells, strict=True), 1)
    )
    return f'<div class="wrap"><table><thead>{head}</thead><tbody>{body}</tbody></table></div>'


def render(grid: Grid) -> str:
    """The page of the grid's last session. A grid with no row still renders, with empty tables."""
    session = grid.sessions[-1] if grid.sessions else None
    cuts = [" cut" if day in grid.rescored else "" for day in grid.sessions]
    scores = [[score_cell(score, cut) for score, cut in zip(row.scores, cuts, strict=True)] for row in grid.rows]
    votes = [[vote_cell(vote, cut) for vote, cut in zip(row.votes, cuts, strict=True)] for row in grid.rows]
    title = f"Phiên {session:%d/%m/%Y}" if session else "Không có phiên"
    note = "vạch dọc tím: phiên đổi thang điểm · " if grid.rescored else ""
    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>VNV · {title}</title><style>{CSS}</style></head><body>
<h1>{title} · {len(grid.rows)} mã điểm cao nhất · {len(grid.sessions)} phiên</h1>
<p>{legend()}</p>
<p>{note}0 = phiên đó không có điểm · ▲ ▼: điểm phiên này so với trung bình {TREND_SESSIONS} phiên \
trước (lệch ≥ {TREND_POINTS} điểm) · ↗: biểu đồ TradingView</p>
<h2>Điểm</h2>
{table(grid, scores)}
<h2>Số decider báo mua</h2>
<p>Mỗi vạch ▮ = 1 decider báo mua (chỉ câu hỏi 20 phiên); không vạch = không decider nào báo mua hoặc chưa có \
quyết định.</p>
{table(grid, votes)}
<footer>{FOOTER}</footer>
</body></html>
"""
