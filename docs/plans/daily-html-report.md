# Daily HTML report and shorter buy-call messages

Status: **done** (planned 2026-12-07, user). Steps 1 to 4 are built (2026-12-07); step 5 is closed by the user on 2026-12-10, after the scheduled runs of 2026-12-08 and 2026-12-09 sent the overview, the page and the buy calls (it waited for the first run after merge: the `production` environment, with the Telegram, OpenRouter and database secrets, is limited to master: a branch run cannot reach them). It changes the messages of [phase-2-llm-decision.md](phase-2-llm-decision.md) step 7 (Vietnamese, plain text, an overview plus one message per buy call): the overview stays, each buy call gets shorter, and a self-contained HTML file joins them.

## Decisions (user, 2026-12-07)

- **The HTML goes to Telegram as a file** (`sendDocument`), one per session, after the overview. Never to GitHub Pages, an artifact or a log: the repository is public and its symbols and buy calls are the channel's content (Phase 2, "Decisions").
- **Self-contained:** inline CSS in `<style>`, no script, no external file, no template library (f-strings and `html.escape`), so it opens offline on a phone.
- **Two tables, laid out like the user's reference (a sector heatmap):** the top 40 symbols by the session's score, highest first, over the last 20 trading sessions (the dates of `vn_stock_prices`, ranked or not: user, 2026-12-07), newest on the right. Columns: STT, symbol, trend arrow, a link to the TradingView chart (`HOSE:<symbol>`), then one column per session (no GTGD column: user, 2026-12-07).
  - **Scores:** each cell the score, its background the colour of its band (user, 2026-12-07): purple ≥80, dark green 70–80, light green 60–70, yellow 50–60, light brick 40–50, dark brick 30–40, dark red 20–30, blue <20. The messages' emoji bands split the same way (🟣 🌲 🟩 🟡 🟠 🟤 🔴 🔵, `libs/analysis/summary.py`), so both show one scale. A session without a score shows 0 (user, 2026-12-07), also in the trend's mean. The colour is the band the messages give the score (to one decimal), the number is printed without its decimal: 59.6 prints 59 in yellow, as the message's 🟡 59.6.
  - **Buy votes:** each cell one bar `▮` per decider that answered buy, darker with more bars; no bar when no decider answered buy or none answered at all (user, 2026-12-07). Only the answers to the 20-session question count (`measure.asks_top20_20`, as the decision report): the older answers were to +3% in 5 sessions, on other candidates. Retired deciders are not counted.
- **Trend arrow:** the session's score against the mean of the 5 sessions before it: ▲ at +3 points or more, ▼ at −3 or less, — otherwise.
- **Scale change:** a session whose scoring weights (`vn_stock_rankings.metadata`) differ from the session before gets a thick left border in both tables (the table of 2026-12-03), so old and new scores are not read as one scale. Found from the data, not a fixed date.
- **Buy-call message:** symbol, line break, session date, the score line (band, setup, votes), the deciders that answered buy with their probability, then the strongest reasons (2 to 3 bullets of one sentence, written by the LLM writer). The deciders that answered skip and the footer leave it (the footer stays in the overview).

```
🟢 HPG
07/12/2026
Điểm 🌲 71.5 · setup ✓ · mua 3/7
claude 0.70 · jev 0.62 · tirex 0.55
• Giá vượt nền 5 tuần, volume gấp 1.8 lần trung bình
• MACD tuần vừa cắt lên
```

## Checklist

### 1. Query
- [x] `libs/decision/history.py`: the last 20 trading sessions up to the session (dates of `vn_stock_prices`), its top 40 symbols in `vn_stock_rankings`, their scores (0 when not scored), the sessions whose weights changed, and per (session, symbol) the buy votes of `vn_stock_decisions` less the retired deciders (`RETIRED` moves there from the notify script, with Kronos's older name).
- [x] Tests on the test database.

### 2. Render
- [x] `libs/decision/page.py`: the HTML of step 1's data, laid out as above.
- [x] Tests: bands, empty cells, bars, trend, scale border, escaping.

### 3. Send the file
- [x] `Channel.send_file(name, content, caption)` and `send_file_all`: Telegram through `sendDocument` (multipart, same retry and pace as `sendMessage`); `Console` writes it under `out/`.
- [x] The notify script builds the page (`vnv-<session>.html`) and sends it after the overview; a failure counts like a failed message, and a page that cannot be built is one failure of its own (its error type only in the log): the buy calls still go out. No candidate: nothing is sent, the page neither.
- [x] `vn_stock_analyze.store` replaces a session's rows on a rerun (review of PR #56): before, a symbol that left the shortlist kept its older row and could enter the page's top 40.

### 4. Shorter buy call
- [x] The layout above; short decider names (`report.SHORT`, also in the overview); the writer answers `reasons`, 2 to 3 one-sentence reasons, strongest first, printed as bullets; the stored reasons as bullets when it fails.

### 5. Done when
- [x] `uv run pytest` ≥ 95% coverage, ruff clean; README and Phase 2 step 7 updated; the first run after merge delivers the overview, the file (it opens as a page on a phone) and the buy calls with 2 to 3 reasons.
