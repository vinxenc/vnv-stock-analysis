# Phase 1 — Screens and analysis (no LLM)

Status: **built and running on GitHub** (2026-11-14): steps 1–4 are implemented and the pipeline has run green on GitHub since 2026-11-11 (workflow_dispatch and the schedule); step 5 is closed (the "not due" path closed by the user on 2026-12-10, see there). The screen takes its session from a history table (see the 2026-11-11 decision), see "Decisions and open items" and the checklist of step 4. Next phase: [phase-2-llm-decision.md](phase-2-llm-decision.md).

Option 1 = "build a short list from the data, then an LLM works on it", split into 2 phases: **Phase 1 has no LLM**, Phase 2 adds the LLM (since 2026-11-14: a buy / skip decision per symbol).

## Decisions and open items

Decided by the user:
- 2026-11-16: the job `vn_stock_screen_done` is gone. `vn_stock_analyze` records the session (`report.as_of`, the session the screen did: every shortlisted symbol has a bar on it) in `vn_stock_screen_history` in the transaction that upserts the ranking, also when no symbol has a score. The workflow is `… → vn_stock_analyze → vn_stock_decision_filter → notification`. A run that fails before the ranking is stored still leaves the session due; one that fails after it (the artifact upload, the decision filter) does not. Older entries below keep the old job.
- 2026-11-11: `prices` is renamed `vn_stock_prices` (migration `0007`, with its primary key and `date` index): every table is named `vn_stock_<thing>` (rule in `CLAUDE.md`). Older entries below keep the old name. `vn_stock_rankings` stores only symbols with a score above 0: insufficient data (null) and 0 points stay in the JSON and the job summary only, and a rerun that drops a stored symbol to null or 0 deletes its row (same transaction as the upsert).
- 2026-11-11: the scores are stored in the database for good (the artifact expires after 7 days). Table `vn_stock_rankings` (migration `0006`), unique on (`date`, `timeframe`, `symbol`), its primary key. Columns: `score` (null = insufficient data), `coverage`, `turnover`, and as JSONB `themes`, `flags`, `indicators` (with their raw values, to tune the thresholds on the real distribution later) and `metadata` (the weights the score was computed with: id, theme, name, maximum points and minimum rows of every indicator; the curves' thresholds are closures and are not in it). **No rank column:** a rerun can leave rows of symbols that left the shortlist, so a stored rank would collide; read the order from `score DESC NULLS LAST, turnover DESC`. `timeframe` is a Postgres enum `daily` / `weekly` / `monthly`, also a field of `AnalysisReport` (default `daily`, the only one computed so far; a new value needs `ALTER TYPE`, and a migration test compares the enum with `Timeframe`). `vn_stock_analyze` upserts the rows after writing the JSON and the job summary (so that job now has the `DATABASE_URL` secret, and a database error never hides the table): a rerun of the session overwrites the row of every symbol it scores again; a symbol that left the shortlist keeps its older row (until 2026-12-07: since then a rerun replaces the session's rows, [daily-html-report.md](daily-html-report.md)). No concurrency group: sharing CD's would let a queued analysis cancel a pending CD (GitHub keeps one pending run per group). A run that starts while CD is still applying the migration fails after the job summary and the session is redone by the next run; two overlapping runs could deadlock or mix snapshots, rare enough to leave as is. `vn_stock_screen_done` still only records the session, after the analysis succeeded.
- 2026-11-11: the screen no longer asks "is the newest session today?" (GitHub delayed the crons past midnight VN, 4 runs failed; the sync run of 2026-11-09 lost its store job). Table `vn_stock_screen_history` (migration `0005`, baseline 2026-11-10) holds the screened sessions; the screen takes the first working day after the newest one and exits 5 (`NOT_DUE`, later jobs skipped) when it is after today; the screen writes its session to `screen_session.txt` (in the `vn-stock-screen` artifact) and the new last job `vn_stock_screen_done` records it in the history only after the analysis succeeded, so a failed run leaves the session due. The `is_holiday` job of the analysis workflow is gone, `vn_stock_get_history` stops at the session of that file, migration `0004` backfilled 2026-11-09 (381 bars).
- 2026-11-06: both crons moved 30 minutes earlier, sync 14:45 VN (`45 7 * * 1-5`) and analysis 15:45 VN (`45 8 * * 1-5`), keeping the one-hour gap. The sync now starts before the 15:00 close; the user accepted this. The line below is the earlier move.
- 2026-10-31: crons moved again, sync 15:15 VN (`15 8 * * 1-5`) and analysis 16:15 VN (`15 9 * * 1-5`), keeping the 15-minute offset. The line below is the earlier move.
- 2026-10-30: both crons moved 15 minutes later, sync 20:15 VN (`15 13 * * 1-5`) and analysis 22:15 VN (`15 15 * * 1-5`): GitHub delays runs scheduled on the hour the most (one analysis run started 5 hours late). The times below say 20:00 / 22:00 for the plan's original design.
- New pipeline, not a replacement: the existing sync workflow keeps filling `prices`, now at 20:00 VN (it was 22:00); the analysis is a second workflow.
- Schedule: GitHub Actions only, 15:00 UTC (22:00 Vietnam), Mon–Fri. `is_holiday` checks **today**: a day off → the rest is skipped, otherwise the later jobs run. The session analysed is today's (the market closed at 15:00 VN). *Superseded on 2026-11-11: no `is_holiday` job, the session comes from `vn_stock_screen_history`, see the first decision above.*
- Ordering: the sync runs at 20:00 VN and takes about 20 min, the analysis starts at 22:00 VN, so the prices are stored well before. A late or failed sync is caught by the date check in `vn_stock_screen`.
- Liquidity filter: **average** turnover (`close × volume`) over the last **20 sessions** ≥ **5 billion VND** (changed from the latest session only, 2026-10-29; from 20 billion to 10 on 2026-12-03, user: 114 symbols instead of 85 on 2026-11-30 locally; from 10 to 5 on 2026-12-04, user, from the session after it, 2026-12-04 itself stays screened at 10: 137 symbols instead of 108 on 2026-12-04 locally, CMG at 8.8 billion among them).
- Jobs: `vn_stock_screen`, `vn_stock_get_history` (reads the existing DB, never writes), `vn_stock_analyze`; the LLM job comes in Phase 2.
- Ranking: one composite score 0–100, buy side, trend / breakout profile, the 24-indicator table below.
- Library for the indicators: **TA-Lib** (see "Libraries").

Decided 2026-11-10 (building step 4; its build checklist was deleted once built, see the git history of `docs/plans/phase-1-step4-analyze-checklist.md`): `vn_stock_get_history` stays its own job (suggestion #1 rejected); candle patterns are TA-Lib's own definitions, the gap handling is fixed later in another pipeline; the history in `prices` comes from the seed migration and the daily sync; the stored history is taken as correct (no missing-session or corporate-action gates); #22–#24 ship with #1–#21; TA-Lib sits behind the `Indicators` interface.

Open, for the tuning pass (needs the real score distribution):
- Weights, thresholds and the listing threshold; re-measure the warm-up minimums (#8–#11).
- Plot the detected divergences and trendlines for about 20 real symbols before trusting #22 and #24.
- Whether to add the hidden bullish divergence.

## Flow

```
existing workflow "VN Stock Prices Sync" (vn-stock-prices-sync.yml), unchanged: cron 20:00 Vietnam (13:00 UTC), Mon–Fri
  … → retrieve_prices → vn_stock_daily_price_store      latest bar of all 406 symbols → prices

NEW workflow "VN Stock Analysis" (vn-stock-analysis.yml): cron 15:00 UTC = 22:00 Vietnam, Mon–Fri (two hours after the sync)
  start-analyze → install
    → vn_stock_screen        next session after vn_stock_screen_history (none due yet: the rest is skipped);
                             drop its illiquid symbols  → shortlist (artifact) + a history row   [2026-11-11: no is_holiday job]
    → vn_stock_get_history   history of the shortlist, read from the DB → history (artifact)
    → vn_stock_analyze       features, signals, ranking → JSON artifact + job summary + upsert scores into vn_stock_rankings   [2026-11-11]
                             + session → vn_stock_screen_history, same transaction   [2026-11-16: no vn_stock_screen_done job]
    → vn_stock_decision_filter   candidates for the Phase 2 deciders → JSON artifact
    → notification
```

The new workflow fetches nothing: it reads the bar of today's session from `prices`, which the sync workflow stores. The sources never return a Saturday session (HOSE is closed).

Out of scope for Phase 1: the LLM call (Phase 2), an agent that explores the data, Telegram / email (GitHub job summary only), news and financial statements (only the `prices` table), and **filling the history in `prices`** (assumed done, see Assumptions).

## Assumptions

- `prices` holds enough history for the shortlisted symbols (260 sessions, set in step 3). It comes from the seed migration `0003_seed_prices` (2025-01-02..2026-11-06, real DNSE history) plus the daily sync; backfilling stays a separate task. The analysis takes the stored history as correct and does not re-check it (decided 2026-11-10).

## Checklist

Every new job follows the existing pattern: `environment: production` when it needs `DATABASE_URL`, ends with the `pipeline-state` action, is added to `notification`'s `needs`, logs through `Logger` (never `print`), has type hints, and keeps the 95% coverage gate.

### 1. Everything runs on GitHub Actions at 22:00 Vietnam time (15:00 UTC), Mon–Fri

- [x] Rename `vn-stock-analysis.yml` to `vn-stock-prices-sync.yml` (it is the "VN Stock Prices Sync" workflow), only the cron changes, `0 15 * * 1-5` (22:00 VN) → `0 13 * * 1-5` (20:00 VN); retrieve + store only. It stays the only writer of `prices`.
- [x] Add a new workflow `vn-stock-analysis.yml`, named `VN Stock Analysis`, cron `0 15 * * 1-5` (15:00 UTC = 22:00 Vietnam, same calendar day), plus `workflow_dispatch`. Same shape as the sync workflow: `start-analyze` → `install` → `is_holiday` → jobs below → `notification`. No `retrieve_prices` and no store job: it only reads `prices`. Reuse the composite actions (`pipeline-state`) and the `uv` cache rule from the README (`prune-cache: false`, only `install` saves the cache). *(is_holiday part superseded 2026-11-11, see the first decision.)*
- [x] The new workflow has its own `is_holiday` job (copy of the sync workflow's, same script) that checks **today** (VN): weekend or public holiday → the rest of the pipeline is skipped; working day → it proceeds. *(is_holiday part superseded 2026-11-11, see the first decision.)*
- [x] `scripts/vn_holiday.py` is unchanged (exit 0 = day off, 3 = working day). The new workflow's `is_holiday` only decides whether the later jobs run: day off → skipped, working day → they proceed. No `session_date` output; the session analysed is today (VN). *(is_holiday part superseded 2026-11-11, see the first decision.)*
- [x] `vn_stock_screen` fails if `max(date)` in `prices` is not today (VN) (the sync failed, has not finished yet, or the source is stale), instead of reporting old data as fresh. `vn_stock_analyze` uses the same "today (VN)" itself (the screen's CSV carries only `code`, no date).
- [x] Nothing runs outside GitHub Actions: no local cron, no extra server.
- [x] Time budget: no retrieval in this workflow, so the whole run should take only a few minutes and finish well before the 09:00 open. GitHub may delay scheduled runs, so keep the margin.
- [x] Update the README: add the new workflow to the files table and its jobs; the sync workflow's description now says 20:00.

### 2. `vn_stock_screen` — drop illiquid symbols (SQL on the latest trading day)

- [x] Job `vn_stock_screen`, `needs: is_holiday`, uses `DATABASE_URL` (ideally a read-only role). *(is_holiday part superseded 2026-11-11, see the first decision.)*
- [x] Check `max(date)` = today (VN) (see 1); otherwise fail.
- [x] SQL: turnover = `close × volume` (thousand VND). Keep symbols with a row today whose **average turnover over their last 20 rows ≥ 20 billion VND per day** = 20,000,000 thousand VND. Keep the threshold as one named constant in the script.
- [x] Symbols with `volume = 0` (halted) drop out naturally; log how many were kept and dropped.
- [x] **Before trusting the threshold, verify the volume definition.** VNDirect's `nmVolume` is matched volume only (no put-through trades); DNSE and VPS `v` must be the same unit (shares) and definition, otherwise a symbol's turnover changes with whichever source answered that day. Compare one liquid symbol on the same day across the 3 sources. Done: README "Adding a price source" (2026-10-29: HPG, VCB, AAM over 8 sessions) and re-run live on 2026-11-06 for HPG, VCB, SSI, VIC: identical close and volume in all 3 sources.
- [~] Market-wide numbers (advancers / decliners / unchanged, total volume, total turnover, median one-day change over every symbol with a row on today's session and the preceding one) were deferred to Phase 2, then **dropped** on 2026-11-14 (Phase 2 assesses each symbol on its own), see [phase-2-llm-decision.md](phase-2-llm-decision.md).
- [x] Output artifact `vn-stock-screen` with `liquid_symbols.csv` (a `code` column, same shape as `data/hose_symbols.csv`, so `read_symbols` is reused). No `market.json` in Phase 1 (deferred, see above).
- [x] Exit 4 (the existing "no data" code) when the shortlist is empty; the job then fails.
- [x] Tests on the real Postgres fixture: threshold edge (exactly 20 billion kept), halted symbol, wrong `max(date)`.

### 3. `vn_stock_get_history` — read the history of the shortlist from the DB

- [x] Job `vn_stock_get_history`, `needs: vn_stock_screen`, uses `DATABASE_URL` (read-only role is enough). It reads, it never writes.
- [x] Download the `vn-stock-screen` artifact, select the last N sessions of those symbols from `prices` (ascending by date), and upload artifact `vn-stock-history` (symbol, date, open, high, low, close, volume, source). `vn_stock_analyze` then needs no DB access.
- [x] N sessions: **260 recommended**. The longest lookbacks of the scoring table decide it (#5 needs 200 rows, #17 needs 250, plus a buffer). With 120 the score still works but #5 and #17 (8 points) are unavailable. See "Minimum history" in the scoring design.
- [x] Log symbols that have fewer than N rows. Missing rows are reported, never fatal; the analysis decides what to skip.
- [x] Exit 4 when no row is found.
- [x] Tests on the real Postgres fixture. Output is a folder `out/vn_stock_history/` with one `<SYMBOL>.json` (JSON array) per symbol, one SQL query per symbol (simple over fast).

### 4. `vn_stock_analyze` — indicators, gates, score (heaviest)

- [x] Job `vn_stock_analyze`, `needs: vn_stock_get_history`, no DB secret (since 2026-11-11 it has `DATABASE_URL`, to upsert the ranking). Input: the `vn-stock-history` artifact.
- [x] Stages, as plain functions in one job: load and validate → features per symbol → signal flags → ranking → output. Built as `libs/analysis` (features, gates, scoring, report, summary) called by `scripts/vn_stock_analyze.py`; no "validate" stage: the stored history is taken as correct (2026-11-10).
- [x] Libraries: TA-Lib (runtime dependency) for the standard indicators, stdlib for everything else. Details, verified facts and open points in "Libraries". Behind the `Indicators` interface in `libs/indicators` (a new library is a new subclass).
- [~] Computation by **rows**, never calendar dates (holidays). A symbol must have a row on today's session; keep only symbols with a row on the preceding session too, put the others in a "missing previous session" list and count them. An indicator with too little history is `unavailable` and a symbol below the coverage gate is `"insufficient data"` (see Scoring design); neither is ever a failure. **Dropped in part (2026-11-10):** it computes by rows, but there is no preceding-session list or "missing previous session" count: the history is taken as correct.
- [~] When a one-day change is beyond the HOSE band (±7%, to be verified), label the symbol "suspected corporate action" **and exclude it from every feature whose window contains that day** (returns, moving averages, highs/lows, volume average); otherwise one ex-rights day skews its features for 20–50 sessions. See Notes. **Dropped (2026-11-10):** no corporate-action detection, no flag; see the note under "Gates and exclusions".
- [x] Output `out/vn_stock_analysis.json` (pydantic model; Phase 2 reads it, so keep it stable): `as_of`, `timeframe` (added 2026-11-11, `daily`), shortlist coverage (e.g. 120 of 406 symbols), counts of `insufficient data` and flagged symbols, sources used, and one entry per symbol as described in "Output per symbol". Upload it as artifact `vn-stock-analysis`. Contract in `libs/analysis/models.py`; the shortlist size is `len(symbols)`, the counts (scored, insufficient data, flagged) are derived from `symbols` and there is no missing-session list or `status` field (`score` is null for "insufficient data").
- [x] Render the ranked symbols (score, coverage, theme subtotals, flags) as a markdown table into `$GITHUB_STEP_SUMMARY`.
- [x] Upsert the scores into `vn_stock_rankings` (unique on date, timeframe and symbol, with the weights in `metadata`, migration `0006`) after the job summary is written (2026-11-11).
- [x] Tests: holiday gap, missing session, halted symbol, too little history, a fake drop, every gate, and one test per indicator. The holiday-gap, missing-session and fake-drop cases went with the dropped gates.
- [x] Ranking = **one composite score per symbol, 0–100, buy side first** (trend / breakout profile). The indicator table, gates and output are in "Scoring design" below. In code: one config table (id, theme, max points, thresholds, direction, minimum rows), an assertion that the maximums add up to exactly 100, one small pure function per indicator, and a test per indicator.

### 5. Done when

- [x] A manual run against a local DB with fake data gives the right shortlist, history and JSON. Done on the real local database (sync of 2026-11-10 plus the DNSE bars of 2026-11-09): 88 symbols screened, 87 scored.
- [x] A real `workflow_dispatch` run shows the score table in the job summary and stores its rows in `vn_stock_rankings` (CD must apply `0006` first). Done: dispatch runs of 2026-11-11, 12 and 13 and the scheduled runs of 11-11 and 11-13 all finished green, including the upsert job step. The stored rows themselves were not queried (production database not checked).
- [x] A day off, or a session already screened: `vn_stock_screen` exits 5 and all jobs after it are skipped, except `notification` (`if: always()`: it still runs and reports the skip); no `is_holiday` job since 2026-11-11. A failed sync (no bar on the session due): `vn_stock_screen` fails instead of reporting old data, and the next run retries that session. The sync workflow's cron and jobs are unchanged. **Partly verified on GitHub:** the failed-sync case was seen on 2026-11-12 (the cron started at 00:06 VN on the 13th, so session 11-13 was due, had no bar, and `vn_stock_screen` failed with `no bar on 2026-11-13`; a false alarm caused by GitHub's delay, and the session was not lost). The day-off / already-screened exit 5 is not seen yet (covered by the screen's unit tests). Closed by the user on 2026-12-10 without seeing it: production runs fine.
- [x] `uv run pytest` ≥ 95% coverage, ruff clean. (98.1%)

## Scoring design (buy side, trend / breakout profile)

The score is a **screening score**, not a buy recommendation. Every number below that is a threshold or a weight is a **placeholder** to be tuned once the real distribution is visible. A pullback / oversold-bounce profile would be a separate table later.

### Mechanics

- 24 indicators in 6 themes (23 since 2026-12-03, ids 1 to 27 with gaps); every indicator scores between 0 and its maximum (never negative); the maximums add up to exactly 100 (assert in code). A "risk" indicator earns points for *not* being overextended or volatile.
- Default curve: a linear ramp, `points = max × clamp((x − lo) / (hi − lo), 0, 1)`, with a direction flag for "lower is better". Yes/no only where the concept is yes/no (#3, #21; the oversold RSIs #8, #25, #26 since 2026-12-03). Percentile rank is used only for comparing symbols (type R); everything else is an absolute threshold (type A).
- Rows are trading sessions, never calendar days. Prices are the adjusted prices stored in `prices`.

### Indicator table (total = 100)

**Rewritten 2026-12-03 (user).** Dropped: #4 (SMA50 rising), #6 and #7 (20- and 60-session returns), #17 (close / 250-session high), and #8's 55–70 zone. Changed: #3 is `≥`; #8 is RSI(14) under 30; #12 is 12 points on the 10-session average; #16 looks at the previous 10 sessions; #24 is 5 points plus a 3-point volume bonus. New: #25 and #26 (weekly and monthly RSI under 30), #27 (the weekly close above the two weeks before, plus a weekly reversal candle). To keep 100: #2 5→3, #5 6→3, #9 4→2, #10 3→2, #13 7→4, #14 5→3, #15 5→3, #20 3→2. The history window went from 260 to 360 sessions for #26. Weeks and months are the completed ones (`features.completed`, Monday to Friday, holidays ignored).

| Theme | # | Indicator | Scoring (placeholders) | Pts | Type | Min rows |
|---|---|---|---|---|---|---|
| **Trend (13)** | 1 | Close vs SMA20 | 0% → +3% above | 3 | A | 20 |
| | 2 | Close vs SMA50 | 0% → +5% above | 3 | A | 50 |
| | 3 | SMA20 ≥ SMA50 | yes/no | 4 | A | 50 |
| | 5 | Close vs SMA200 | 0% → +10% above | 3 | A | 200 |
| **Momentum (22)** | 8 | Daily RSI(14) oversold | yes/no: RSI < 30 | 3 | A | 45 |
| | 9 | MACD histogram > 0 | PPO histogram, 0 → +0.5% | 2 | A | 70 |
| | 10 | MACD histogram rising | change vs 3 sessions ago, 0 → +0.3% | 2 | A | 55 |
| | 11 | MACD fresh bullish cross | only while the histogram is > 0; full if crossed within 1 session, 0 after 6 | 2 | A | 70 |
| | 25 | Weekly RSI(14) oversold | yes/no: RSI of the completed weekly closes < 30; unavailable under 15 weeks | 5 | A | — |
| | 26 | Monthly RSI(14) oversold | yes/no: RSI of the completed monthly closes < 30; unavailable under 15 months (about 330 sessions). Wilder's RSI on 15 to 17 months has not converged: a known limit | 8 | A | — |
| **Money flow (22)** | 12 | Volume vs 10-session average, up days only (the output shows the real ratio as `volume_vs_average` and `up_day`) | 1× → 2× (0 on a down day) | 12 | A | 11 |
| | 13 | Up-volume / down-volume over 20 sessions | 1× → 2×; full points when there was no down-volume | 4 | A | 21 |
| | 14 | Turnover: 5-session average / 20-session average | 1× → 1.5× | 3 | A | 21 |
| | 15 | Close location in the day's range | (close − low) / (high − low), 0.5 → 0.9; unavailable when high = low (locked at the ceiling or floor) | 3 | A | 1 |
| **Position (24)** | 16 | Close / previous 10-session high | 0.93 → 1.0 | 2 | A | 11 |
| | 18 | Higher lows | lowest low of the last 10 sessions vs the 10 before, 0% → +3% | 4 | A | 20 |
| | 24 | Descending trendline breakout | see definitions; 5 for the breakout, +3 when #12 earns ≥ 6 of its 12 points today (an up day at ≥ 1.5× its 10-session volume) | 8 | A | 70 |
| | 27 | Weekly close above the two weeks before | the last completed week closes above the closes of the 2 weeks before it: 5; its weekly candle is also a bullish reversal pattern (#23's four, on the weekly bars): 5 more; unavailable under 3 weeks | 10 | A | — |
| **Risk (9)** | 19 | Not overextended | full at ≤ +8% above SMA20, 0 at ≥ +18% | 4 | A | 20 |
| | 20 | Low volatility | std dev of daily returns over 20 sessions, lower is better, percentile rank | 2 | R | 21 |
| | 21 | No distribution day in the last 10 sessions | yes/no; a day with a drop ≥ 3% on volume ≥ 1.5× average voids it | 3 | A | 21 |
| **Reversal (10)** (gated until 2026-12-03) | 22 | RSI bullish divergence | see definitions | 5 | A | 60 |
| | 23 | Bullish reversal candle pattern | see definitions | 5 | A | 60 |
| | | **Total** | 13 + 22 + 22 + 24 + 9 + 10 | **100** | | |

<details><summary>The table before 2026-12-03</summary>

Trend (23): #1 3, #2 5, #3 SMA20 > SMA50 4, #4 SMA50 vs 10 sessions ago 0% → +2% 5, #5 6. Momentum (20): #6 20-session return, percentile rank, 5; #7 60-session return, percentile rank, 4; #8 RSI(14) 0 at ≤ 40, full 55–70, 0 at ≥ 85, 2; #9 4; #10 3; #11 2. Money flow (25): #12 on the 20-session average 8; #13 7; #14 5; #15 5. Position (12): #16 previous 20-session high 2; #17 close / 250-session high 0.75 → 0.95, 2; #18 4; #24 4. Risk (10): #19 4, #20 3, #21 3. Reversal (10): #22 5, #23 5.

</details>

About three quarters of the points come from price (trend, momentum, position, risk) and a quarter from volume and money flow; for this profile that is intended, and the money-flow block is the independent check. "MACD line > 0" is deliberately absent: it equals EMA12 > EMA26, a faster version of #3.

### Definitions

**MACD (#9–#11).** Normalised by price so symbols of any price level compare: `PPO = (EMA12 − EMA26) / EMA26`, `signal = EMA9 of PPO`, `histogram = PPO − signal`. EMAs are seeded with the SMA of the first n closes and run over the whole history window. **Warm-up rule for every EMA / Wilder-based indicator (#8–#11, #22).** Their value depends on how many rows are fed in. Run the indicator on the last L rows and on 1500 rows of 300 synthetic random walks, convert the difference into score points through the indicator's own ramp, and take the smallest L where the 99th-percentile error is ≤ 0.5 point. Measured: #8 45 rows, #9 70, #10 55, #11 70, #22 60 (the min-rows column; measured on synthetic prices, to be re-measured on real history). For reference, the raw PPO histogram error is 0.03% of price at 61 rows against a typical histogram of 0.43%, i.e. strict "trust" would need about 100 rows, but that is stricter than the score needs.

**RSI (#8).** Wilder RSI(14), seeded with the average of the first 14 changes (identical to TA-Lib at any row, verified).

**#22 RSI bullish divergence (regular).**
- Pivot low = a session whose `close` is lower than the 3 sessions before and the 3 after it. Confirmation needs 3 sessions after the pivot, so the signal always **lags by about 3 sessions**.
- Take the two latest pivot lows L1 (older) and L2 (newer) within 40 sessions and at least 5 sessions apart.
- Conditions: `close(L2)` at least 1% below `close(L1)`; `RSI(L2) > RSI(L1)`; `RSI(L1) ≤ 45`; now `close > close(L2)` and `RSI > RSI(L2)`.
- Points = max × ramp of `RSI(L2) − RSI(L1)` over 0 → 8 × recency (full when L2 is within 10 sessions, falling linearly to 0 at 25 sessions).
- **Memory of 3 weeks** (user, 2026-12-03): the conditions above are checked as of today and as of each of the 14 sessions before; the most recent session on which they held gives the points (its strength, as of that session). So a divergence keeps counting for 15 sessions even once the price has fallen back under L2 (CMG: seen from 2026-11-12 to 11-16, gone on 11-17 when the close fell under its low, about 10% lower by 11-26).
- Raw value in the output: when it was seen (`seen_sessions_ago`), and the date (sessions ago, from today) and RSI of L1 and L2.
- Option not in the table: the *hidden* bullish divergence (higher low in price, lower low in RSI) fits an uptrend better; the regular divergence mostly signals leaving a downtrend (it rarely fired under the uptrend gate, dropped on 2026-12-03). Count how often each fires once history exists.

**Superseded (2026-11-10):** the implementation uses TA-Lib's own definitions of these four patterns (`Indicators.bullish_patterns`), not the gap-free ones below. TA-Lib's morning star and piercing line need a gap, so they will rarely fire on HOSE; the gap handling is fixed later in another pipeline. The weights, context, volume and recency rules below still apply.

**#23 Bullish reversal candle pattern.** Four patterns, defined on the candle bodies and **without gap rules** (HOSE opens through the ATO auction, so textbook gaps almost never occur):
- *Bullish engulfing:* previous candle bearish, this one bullish with `open ≤ previous close` and `close ≥ previous open`.
- *Morning star (3 candles):* a long bearish body, then a small body (≤ 30% of the first body), then a bullish candle closing above the midpoint of the first body.
- *Piercing line:* a long bearish body, then a bullish candle with `open ≤ previous close` closing above the midpoint of the previous body but below the previous open.
- *Hammer:* lower shadow ≥ 2× the body, upper shadow ≤ 1× the body, body in the upper part of the range.
- ~~Context: the 5-session return before the pattern is ≤ −3%.~~ Dropped (user, 2026-12-03): it threw away the patterns that come a few sessions after the low (CMG's engulfing of 2026-12-03, 5 sessions after its low, +1.8% over the 5 sessions before). The uptrend gate below is dropped the same day.
- Only the strongest pattern counts: engulfing and morning star 1.0, piercing line 0.8, hammer 0.7. Multiply by 1.0 if the last candle's volume ≥ 1.2× the 20-session average, otherwise 0.6, and by recency (completed today 1.0, one session ago 0.6, two sessions ago 0.3). Points = 5 × all factors.
- Raw value in the output: the pattern name and the date. Skip any candle with `high == low` (locked at the ceiling or floor).

**#24 Descending trendline breakout** (a "diagonal resistance"). The line is built and validated on the 60 sessions ending at t−3, so a breakout in the last 3 sessions cannot invalidate its own line; the breakout is tested on t−2, t−1 and t.
1. Pivot highs: `high` above the 3 sessions before and the 3 after (so the latest usable pivot is at t−6).
2. For each pair of pivot highs at least 8 sessions apart with a falling line (x = session index, y = `ln(high)`), keep the line only if no `high` between the first pivot and t−3 exceeds it by more than 0.5%.
3. Choose one line: most touches (other pivot highs within ±1% of it), then the longest, then the most recent.
4. Extend it to today to get `L(t)`.
5. "Just broke out": the breakout session b is the first session in t−2..t with `close(b) ≥ L(b) × 1.01` while the close just before it was below `L × 1.01`. Recency factor by b: t 1.0, t−1 0.6, t−2 0.3 (as #23). The breakout must still hold, `close(t) ≥ L(t)`, and must not have run far, `close(t) ≤ L(t) × 1.07`.
6. Multiply by 1.0 if volume ≥ 1.5× the 20-session average, otherwise 0.6; by 1.0 for ≥ 3 touches, 0.7 for 2.
- Raw value in the output: the dates and highs of the two anchor pivots, `L(t)`, the number of touches.
- Known limits: subjective (the rule only makes the line stable from day to day), late by the pivot confirmation, and fake breakouts are common. Check about 20 symbols by plotting the detected lines once history exists, before trusting the weight.

### Libraries (decided: TA-Lib)

- **Decision:** TA-Lib (`TA-Lib` 0.8.2 on PyPI, requires numpy) for the standard indicators, stdlib for the rest. The review recommended stdlib only (see the comparison below); that stays a valid fallback.
- **Packaging:** add `TA-Lib` to the **runtime** dependencies in `pyproject.toml` (the workflow installs with `--no-dev`), refresh `uv.lock` (CI uses `--locked`), and expect `pip-audit` to cover numpy and TA-Lib too. The wheel bundles the C library (cp312: manylinux x86_64 4.1 MB, macOS arm64 3.3 MB); numpy adds 16.7 MB on Linux. The README's uv cache rules apply (the `runtime` cache key follows `uv.lock`).
- **Use TA-Lib for:** SMA (#1–#5), EMA, RSI(14) (#8, #22), the PPO line (#9–#11), STDDEV (#20), and the candle patterns that fit (engulfing, hammer).
- **Stdlib for the rest:** pivots (#22, #24), the trendline search, percentile rank (#6, #7, #20), ramps, gates, coverage.
- **Checked** once in a throwaway environment on synthetic prices (nothing was kept; re-verify when implementing):
  - `talib.EMA` and `talib.RSI` equal the plan's definitions at every row (SMA-seeded EMA; Wilder RSI seeded with the average of the first 14 changes): every row of 50 series of 300 rows, maximum difference about 1e-13. `SMA` too.
  - `talib.MACD` does **not**: it is absolute (not price-normalised) and seeds its fast EMA differently, so it agrees with the plan only after about 150–200 rows. Use `ppo = talib.PPO(close, 12, 26, matype=1) / 100`, then `histogram = ppo - talib.EMA(ppo, 9)` on the non-NaN part. This reproduces the plan's PPO histogram (maximum difference 7e-18).
  - `talib.CDLMORNINGSTAR` and `talib.CDLPIERCING` fired only on patterns **with a gap** and returned 0 on the gap-free variants; `CDLENGULFING` and `CDLHAMMER` fired as expected (one hand-built example per case, not a statistical test). The plan defines all four gap-free because HOSE opens through the ATO auction. Decided 2026-11-10: use TA-Lib's own definitions (through `Indicators.bullish_patterns`); the two gap-based patterns will rarely fire on HOSE, and the gap handling is fixed later in another pipeline.
- **Boundary:** TA-Lib returns numpy arrays padded with NaN. Convert NaN to `None` ("unavailable") at the boundary and keep pydantic models for results (README code rules).
- **Warm-up table:** the min-rows column was measured with stdlib prototypes whose EMA, RSI and PPO equal TA-Lib's, so it holds. Re-measure only if `talib.MACD` is used instead of the PPO recipe above.
- **Tests:** golden values from TA-Lib are circular when TA-Lib is also the runtime library. Test the wiring (thresholds, NaN → `None`, gates, ramps) on small hand-computed series, and use hand-built candles for the gap-free patterns.

Comparison behind the decision (PyPI wheels for Linux x86_64; `uv.lock` has none of numpy, pandas, polars or scipy today):

| Library | Added to the runtime | Measured / checked |
|---|---|---|
| stdlib | 0 | 26 lines for SMA, EMA, MACD, RSI, percentile rank; equals TA-Lib for EMA and RSI; 21 ms for 150 symbols × 260 rows |
| **TA-Lib 0.8.2** | 4.1 MB + numpy 16.7 MB | chosen; candle rules need gaps for morning star and piercing line |
| pandas 3.1.0 | 12.0 MB + numpy + python-dateutil | 78 ms; its RSI seeds with the first value, differs from Wilder's SMA seed by about 1e-8 |
| polars 2.1.0 | about 55 MB (runtime package 53.9 MB) | 1.7 ms, vectorisable half of the work only |
| pandas-ta 0.4.71b0 | very large | beta; pins `numba==0.61.2`, which forces numpy < 2.3 and pulls llvmlite |
| ta 0.11.0 | not installed | last release 2023-11-02, sdist only |

Speed does not matter at this size (all are far below one second against a 20-minute job); the differences are dependency weight, correctness conventions and code size.

### Gates and exclusions

**Superseded (2026-11-10):** the Missing session and Corporate action rows below are dropped; `vn_stock_analyze` takes the stored history as correct, see "Decisions and open items" above. Phase 2's `suspected corporate action` flag goes with them.

| Gate | Rule |
|---|---|
| Liquidity | Step 2 already dropped symbols below 20 billion VND turnover. |
| Coverage | Compute a score only when the **available points ≥ 80**; show the coverage next to the score. Otherwise the symbol is `"insufficient data"` with no number, so a symbol with two days of data cannot reach 100 on a few cheap indicators. |
| ~~Uptrend (#22, #23)~~ | **Dropped (user, 2026-12-03)**: #22 and #23 now count whatever SMA50 does, so a reversal at the end of a downtrend scores (CMG on 2026-12-03: an engulfing and a divergence seen 14 sessions before, SMA50 −6% over 10 sessions). Was: counted only when **SMA50 is not falling** (the raw value of #4 is ≥ 0), i.e. a pullback inside an uptrend; gate closed: 0 points, status `gate_closed` (kept in the output contract for older reports); the reason given then: without this gate, reversal points reward falling symbols that the trend items score low, and the two cancel out. |
| Missing session | A symbol whose fetch failed on some day has a gap in the history, so N rows cover more than N sessions, and two ceiling days around the gap look like one +14.5% jump. Build the **market calendar** from the distinct dates in the history artifact; run the band check only between *adjacent market sessions*; any fixed-window indicator whose window contains a market session missing for that symbol is *unavailable*; EMA / Wilder-based ones simply continue across the gap (skipping one row costs little). |
| Corporate action | A one-day change beyond the HOSE band (±7% to be verified; a symbol's first trading day after `listed_date` in `data/hose_symbols.csv` uses ±20%) marks the symbol "suspected corporate action". Any indicator whose window contains the jump is *unavailable*: fixed windows (SMAs, highs, returns, volume averages) exactly; EMA / Wilder-based ones (#8–#11, #22) are restarted from the first session after the jump and become available again once the rows since the jump reach their normal minimum rows, because their memory fades instead of ending; #23 when its 3 candles or its 5-session context contain it; #24 when its 60-session window contains it. A fake drop would otherwise look like a big bearish candle followed by a "reversal". A jump within the last 20 sessions removes most indicators, so the symbol becomes `"insufficient data"` until the history is refreshed. |

Flags, shown next to the score and **not** changing it: close within 0.5% of the ceiling (+7%, "locked, hard to buy"), new listing, suspected corporate action, low coverage.

### Output per symbol

`score` (null when the coverage gate fails), `coverage` (available points), theme subtotals, and for each indicator `id`, `points`, `max`, raw values, and `status` (`scored`, `gate_closed` or `unavailable`), plus the flags. Sort by score, ties by turnover. Phase 2 and the tests need the raw values, so the ranking is never a black box.

### Minimum history (computed from the table above)

| Rows in the history | Points available |
|---|---|
| 60 or fewer | at most 78 (not scored) |
| **61–69** | **82 (first scored row count)** |
| 70 | 92 |
| 200 | 98 |
| 250 or more | 100 |

The floor is 61 rows with a margin of 2 points. Any new indicator with a longer lookback moves the floor up by about 10 rows. Step 3 asks for 260 sessions so every indicator is available.

### Behaviour to expect

- Nobody reaches 100: the 10 reversal points and the breakout items rarely fire together. A breakout leader tops out at 90 and a pullback setup much lower, so the listing threshold (e.g. ≥ 60) must come from the real score distribution.
- Stacking: one event can fire several related items (MACD rising + cross + divergence + candle ≈ 15 points at a pullback bottom; trendline breakout + 20-session high + volume + MACD cross at a breakout). Accepted for now.
- The weights are a hypothesis. Once history exists, check them by score decile against the 5- and 20-session forward returns (not part of Phase 1).
- Candle patterns have low reliability, hence only 5 points.

## Simplification suggestions (ponytail review)

From a `/ponytail-review` of these plans on 2026-10-28. Outcome (2026-11-10): #2, #5 and #6 applied; #1 rejected (the user wants independent jobs); #4 not applied (#22–#24 ship with the rest); #3, #7, #8 not applicable or dropped. Rough saving: about 400 lines of code and yaml that are not written yet (about 250 of them only deferred).

1. **Merge `vn_stock_get_history` into `vn_stock_screen`** (steps 2 and 3): same database, same session, so one runner and one artifact hop less and about 35 lines of yaml; `vn_stock_analyze` still gets no database secret. The user designed four jobs, so this is the user's call.
2. **Defer `market.json`** (breadth, median change) to Phase 2: no indicator uses it any more. **Done** (decided 2026-11-06; tracked in Phase 2).
3. **Volume-definition check** (step 2): compare one liquid symbol across the three sources once by hand, instead of keeping it as a checklist item that implies shipped code.
4. **Stage #22–#24 after #1–#21**: 14 points but the heaviest code (pivots, four candle patterns, the trendline search) and the least reliable ones per this document. Caveat: the coverage gate is written against the full 100 points; with #22–#24 unimplemented nobody would reach 80 available points before 200 rows, so the gate would have to be computed against the implemented points (e.g. available ≥ 80% of implemented).
5. **Move `connect()`** (10 s connect and 60 s statement timeouts) from `scripts/vn_stock_daily_price_store.py` to `libs/db/__init__.py` next to `database_url()`, because steps 2 and 3 need it. Do not copy it or import from a script module. **Done** (`libs.db.connect`; the shared `VN_TZ`, `NO_DATA` and `MIN_COVERAGE` live in `libs/constants.py` for the same reason).
6. **Step 3 output:** write JSON with `Price.model_dump(mode="json")` and read it back with the existing `read_prices` (it validates and drops duplicates); no new reader.
7. **Document hygiene:** move "Facts for the backfill task" to that task's own plan; delete Phase 2's "After Phase 2" paragraph; Phase 2's ticker check with the `VND` exception (about 10 lines) guards a failure the score table already exposes, so add it only when the LLM actually invents a ticker.
8. **Dropped:** the `session_date` job output; the session is simply today (VN).

## Notes

**Indicator 12's raw value** (2026-11-16): `volume_vs_average` in the output is the real ratio on every session, with `up_day` (1 or 0) next to it; the points still count only on an up day. Until then the raw value itself was 0 on a session that was not an up day, which the Phase 2 LLM read as "no volume". Rankings stored before that date keep the old meaning (they have no `up_day` key). Phase 3 must choose which of the two it feeds its models.

**A mixed adjustment seen in production** (2026-11-16, VPI): the stored bars of 2026-10-28 to 2026-11-06 are about 10% above the bars around them (a +12.5% and a −10.6% one-day change, beyond the ±7% band), which looks like an ex-rights adjustment applied to some bars only; not checked against the corporate action. Its volatility (#20) and distance to the high (#16, #17) were wrong that day, and the LLM's reason quoted both. See the ±7% item above and review-debt item 11.

### Adjusted prices skew the history

All 3 sources return **adjusted** prices (`vndirect.py` reads the `ad*` fields to match DNSE and VPS). Adjusted past prices change whenever a new corporate action happens, while a row already stored in `prices` keeps the value it had when stored. On an ex-rights day, today's `close` compared with the stored previous `close` gives a fake drop, and it pollutes every moving average, high and return whose window contains that day. Phase 1 does not refresh stored history, so `vn_stock_analyze` must detect it (step 4); the real fix is to re-fetch the history of the shortlist periodically, which belongs to the backfill task.

**Fixed going forward (2026-11-27, PR #38).** The sync works on sessions, not on the wall-clock day, like the screen:
- `next_session` (`scripts/vn_stock_price_sync_session.py`) takes every session from the first working day after the newest row of `vn_stock_price_sync_history` (migration `0010`, seeded with 2026-11-20) to the newest session HOSE has closed (14:45). Its output `sessions` (`first..last`) is the `SESSIONS` of the next jobs; it is empty only when nothing has closed since the newest stored session, and the rest is skipped: a day off empties it only once the sessions before it are stored (a Saturday run after a stored Thursday still takes Friday). It replaces `is_holiday`, so a Friday run that GitHub delays past midnight still stores Friday, and a run after a failed or missed one catches every session up at once (no lag that only a manual run clears).
- `dividend_history` (`scripts/vn_stock_dividend_history.py`) asks VNDirect's events (`/v4/events`, types `DIVIDEND`, `STOCKDIV`, `KINDDIV`, `ISSUE`; `effectiveDate` is the ex-rights date, checked on FPT, BVH, MSH and VPX in November 2026; 2 retries) which HOSE symbols go ex-rights on a working day from the first session to today. It re-stores each one's whole history from 2019-01-01 to the last session, one DNSE request per year (VNDirect for every year when DNSE fails; not VPS: checked on 2026-11-27, its bars up to 2021-05-31 ignore the older corporate actions, HPG 2019-01-02 at 9.92 against 7.30 on DNSE and 7.293 on VNDirect, while DNSE and VNDirect agree within 2% on FPT, BVH, HPG, VPX and VPI from 2019, the same dates, the 2026-11-27 ex-rights dates already applied), and deletes the stored rows the source no longer has between the first and last bar of each year it returned, so the stored history is the source's own. A stored row past a year's last bar is kept, never deleted on the word of a source that may lag on that session (no later run would fetch it again); the sessions due need no delete, since the retrieval fetches them again right after. DNSE already quotes the adjusted history after midnight on the eve, so the 14:45 run sees it, and a catch-up whose sessions end before an ex-rights date still fetches bars adjusted for it: that is why the days up to today count.
- `retrieve_prices` fetches the sessions' bars of every symbol in one request each (`get_history(symbol, first, last)`, DNSE → VNDirect → VPS, VPS last for the reason above, bars outside the span dropped). A session is kept when 90% of the symbols have a bar on it. One below that after the newest kept session stays due (bars not published yet, a partial outage); one below it before that session is asked again for that day alone, one request per missing symbol through every source (a span request stops at the first source with any bar, so a hole in DNSE never reached the others), never stopping early. A source that fails there keeps that day and the later ones due; a day no source has a bar of any symbol on is a closure missing from `CLOSURES`, dropped; a day some symbols traded on is stored as the sources have it, even under 90% (a later run would get the same answer, and dropping it would stop the screen on a trading day). The workflow runs one sync at a time (`concurrency`). A working day without any bar is a closure the holiday calendar does not know: it is logged and passed over, so it never blocks the sync. The store records every session it stored in the history (one row each, since 2026-11-28; the first run after the deploy recorded only 2026-11-27) in the same transaction as the upsert. A run that fails anywhere leaves the sessions due.
- A first version adjusted the stored history in place from the 10 days the sync fetched (a factor, a log table); it was dropped for this one before merging.

Not covered:
- Older ex-rights dates (VPI 2026-11-09 and before, the seed being 2026-11-20) are left as they are for now; `SESSIONS=<ex-rights date>..<newest stored session> uv run python -m scripts.vn_stock_dividend_history` repairs them (every ex-rights date from the first one to today).
- Bars before 2019 are not refreshed; outcomes already filled across an ex-rights date (`vn_stock_decisions.hit`) are not recomputed, and the stored rankings keep the values they were scored with.
- `vn_stock_screen` still screens one session per run: after a sync that caught several sessions up, the analysis catches up one per day.

### Known limits

- A cash dividend smaller than the price band cannot be told apart from a real drop without an events calendar; it stays in the data.
- To verify: whether a stock's first session after a long trading suspension also gets a wider band, like a new listing. If so, the corporate-action check needs the same exception.

### Facts for the backfill task (not Phase 1)

- `dnse.py` and `vps.py` already call a history endpoint with a `from/to` window (10 days, keeping only `[-1]`); `vndirect.py` calls with `size=1`. So `get_history` is mostly a parameter change.
- DNSE and VPS count calendar days, VNDirect counts sessions: define the parameter as sessions and trim.
- VNDirect may answer in descending order: `get_history` must return ascending dates (done in PR #38, which also dropped `get_latest_price`: the sync asks every source for the sessions' bars).
- The volume-definition check is already in step 2; it matters for any history the backfill writes too.

### Open questions

1. ~~How to compute in `vn_stock_analyze`~~ Plain Python on the history artifact (done).
2. Weights and thresholds: tune them after seeing the real score distribution. Also decide whether to add the hidden bullish divergence, and where to set the listing threshold.
3. ~~History length N~~ 260 (done, `SESSIONS`).
4. ~~Who fills the history in `prices`~~ The seed migration `0003_seed_prices` plus the daily sync.
5. ~~Candle patterns with TA-Lib~~ TA-Lib's own definitions; gap handling later, in another pipeline.
6. ~~Which of the ponytail suggestions to apply~~ #2, #5, #6 applied; #1 rejected; #3, #4, #7, #8 not applicable or dropped.
