# Phase 6 — 20-session horizon: relative-strength label, MACD entry setup, weekly chart

Status: **in progress** (planned 2026-11-30, user). Step 1 is built (2026-12-01); steps 2 and 3 are built together, one PR (user, 2026-12-02); step 5 is moved to [tech-debt.md](tech-debt.md). It replaces the 5-session question of every Phase 2 decider ([phase-2-llm-decision.md](phase-2-llm-decision.md)): the 5-session forward test is not kept (user, 2026-11-30). Its hypotheses are written down here **before** any test on unseen data, as Phase 3 did ([phase-3-logistic-regression-score.md](phase-3-logistic-regression-score.md)). Work through the checklist in order: one step = one PR.

## Why

The exploration of 2026-11-30 (scripts kept outside the repository; numbers on the Phase 3 panel `out/features_step4.csv`, 403 sessions from 2025-04-17, entry at the **open of t+1**, the first price a decision taken after the close can get):

- **The 5-session label does not fit the score.** Score ≥ 40 reaches `hit_3pct_5` in 25.6% of rows against 23.0% below 40 over the whole panel, but less often than below 40 in 2026 Q2, Q3 and Q4 (17.1/14.1/14.4% against 18.3/19.0/18.1%). The walk-forward IC was −0.070 (t −2.0) on the candidates (`out/baselines.md`).
- **`hit_3pct_5` buys a price nobody gets.** It counts from the close of t. On limit-up days the whole 5-session gain (+1.55%) is the next open's gap (+2.05%); from the next open the mean is −0.48%, the median −1.17%.
- **At 5 sessions the only stable inputs are negative** (both halves, both regimes): `max_return_20` IC −0.066, `return_volatility` −0.073, `limit_up_days` −0.059, `range_pct` −0.059. Nothing positive above IC +0.02.
- **The score ranks nothing at any horizon** (rank IC −0.02 to −0.03 from 3 to 60 sessions) but fattens both tails: at 20 sessions, score 60+ gains ≥ 10% in 21.4% of rows and loses ≥ 10% in 18.2%, against 12.8% and 11.0% under 20.
- **Its edge is in the right tail over 15 to 30 sessions.** Mean spread of score ≥ 40 over < 40 in an up market (equal-weight index above its own 50-session average at t): +0.25% at 5 sessions, +1.71% at 15, +1.83% at 20, +2.29% at 30, +0.87% at 60. In a down market it is negative at every horizon.
- **On a top-20% label the score helps in both regimes**: rate of the label below (base 20.4%) by score bucket: under 20: 19.6% (down) / 19.1% (up); 40–60: 23.5% / 21.6%; 60+: 27.0% / 25.3%.

Every number above was found by looking at the data, with several variants tried; none is a result.

## Decisions (user, 2026-11-30)

- **Holding period: 20 sessions.** Entry at the open of t+1, exit at the close of t+20 at the latest (the exit rule below can end it sooner).
- **Label `top20_20`**: true when that return is above the 80th percentile of the session's universe (the screen's liquid symbols of t), **or** at least +20%. A top-20% symbol in a falling market is still strong against the market: that risk is accepted. (The +20% leg adds almost nothing: 97.9% of +20% rows are already in the top 20%.) The label is what the deciders are asked and scored on; the exit rule is measured apart (step 5).
- **Everything moves to 20 sessions**: no 5-session label, outcome or question is kept.
- **The entry setup is an input, not a filter.** Candidates stay score ≥ `MIN_SCORE` (about 34 a session in the panel); every decider sees the setup, and the LLM and Jev prompts tell them to **prefer** the symbols that meet it:
  - daily MACD (12, 26, 9) crossed above its signal **within the last 2 sessions** and still above (`CROSS_SESSIONS = 2`): the market settles T+2.5, so a share bought on t+1 can first be sold on the afternoon of t+3, and an early entry leaves room for a stop;
  - weekly MACD low and turning up: the MACD line below 0, and the histogram ≤ 0 and higher than the week before. Weekly bars are the completed weeks (Monday to Friday) up to t, built from `vn_stock_prices`.
- **Exit rule** (strategy, not label; **later**, user 2026-11-30: the system only recommends buys, whoever buys manages the sale): sell when the return from the entry reaches **+15% on a close** (75% of the +20% target), or when a **distribution phase** starts, whichever comes first; otherwise at the close of t+20. Never before the shares arrive (afternoon of t+3).
- No market-regime filter; results are also reported split by regime.

## Hypotheses (fixed before the test)

- **H1**: among candidates with score ≥ 40, the rate of `top20_20` is above the **session's own base rate**: the share of `top20_20` over the whole universe of that session, computed, not taken as 20% (the +20% leg and ties at the percentile move it).
- **H2**: among those candidates, the ones that meet the entry setup reach `top20_20` more often than the others. Exploration, cross within 5 sessions: 31.8% (173 rows) against 22.8% for score ≥ 40 alone; within 2 sessions: 30.9% (68 rows, 0.18 a session; none in the first half of the panel). The daily cross alone (within 2 sessions, 4.6 a session) does not: 22.1%.
- **H3** (secondary): candidates with the daily cross but the weekly histogram already > 0 do worse than H2 (exploration, cross within 5: mean −3.4%, median −4.9%; within 2: −3.7%, −5.0%).
- **H4**: the deciders' `buy` beats the base rate of the candidates on `top20_20`, per decider, against the baselines "every candidate" and "the top 5 by score".

The test: forward, one look, after about 12 non-overlapping 20-session periods (about one year), per-period rate minus the base rate with a t-statistic on non-overlapping periods. Every row of the panel up to 2026-11-27 has been looked at, so no historical hold-out is left. H2 will have few rows (0.18 a session): its test may need longer, or be read as a sanity check only.

## Checklist

### 1. Outcome, label and migration
- [x] `libs/decision/outcome.py`: `HORIZON = 20`, the label `top20_20` (entry at the open of t+1, the close of t+20, the session percentile over the screen's universe of t, or +20%); `TARGET` and `MAX_MOVE` reviewed for 20 sessions.
  - Built (2026-12-01): `TARGET` is gone; `TOP_SHARE = 0.2`, `BIG_MOVE = 0.20` and `TARGET_FORECAST = 0.10`, all `Decimal`. `MAX_MOVE` stays 0.075: it bounds a one-day move, whatever the horizon.
  - The universe of t is the screen's rule (`MIN_TURNOVER` over `TURNOVER_SESSIONS` rows, a traded bar on t), recomputed in `_FILL` from `vn_stock_prices`: `vn_stock_rankings` leaves out the symbols scored 0 or null, so it is not the universe. Only its symbols with an outcome are ranked (a symbol halted or past an ex-rights gap drops out).
  - "Above the 80th percentile" is a rank, in integers: more than 80% of the session's other ranked symbols returned less (`percentile_20`, ties share the lower rank, so a tie at the cutoff is not above it); `hit` is that or `return_20` ≥ +20%. The Python form is `outcome` plus `rank`, and `test_panel.py` checks it against the SQL on every rule.
  - Every symbol decided on t is in the universe of t too (PR #49 review): bars re-stored since the screen (a dividend adjustment) can put a candidate just under `MIN_TURNOVER`, and it must not lose its outcome. The panel has no decisions, so its universe is `replay`'s alone.
  - A bar stored late changes the ranking of its session (PR #49 review), so `_FILL` recomputes every decision of the last `REFRESH_SESSIONS` (40) stored sessions on each run and writes only what changed (`refreshed` in the counts; `cleared` when a bar re-stored beyond `MAX_MOVE` breaks a window already filled, which empties its outcome, second PR #49 review); an older decision is final, filled or empty, and no longer counted as due. This also bounds the cost: the rows left empty for good no longer keep their session due forever.
  - On the local database (2026-12-01, rolled back): every symbol of the 21 sessions from 2026-09-08 to 2026-10-06 as a decision filled 1,720 rows (the universes; 346 hits, 20.1%) in 0.6 s (18.5 s with a per-row count before the `GROUP BY`). For 2026-10-01 the panel's Python label equals the SQL one on all 80 symbols; the whole panel labels 47,911 rows, `top20_20` share 20.3%.
  - Known limit: a bar of t+1 with volume 0 (a halt; 107 of the 181,375 stored bars) still gives the entry its open, which nobody could trade. No stored open is null or ≤ 0.
- [x] Migration on `vn_stock_decisions` (`0012`): drop `return_5`; add `return_20`, `percentile_20` and `hit10_20` (nullable; `hit10_20` is the forecast deciders' event, close of t+20 ≥ 1.10 × close of t), `percentile_20` with `ck_vn_stock_decisions_percentile_20` (0 to 1) in the migration and the model, and a test that Postgres refuses a bad value; `hit` keeps its name and now means `top20_20`, emptied by the migration. Nothing is lost: a 5-session return can be recomputed from `vn_stock_prices`, and the rows decided under the 5-session question keep their prompt version in `input`, so they stay apart in the report.
- [x] The outcome job fills them once t+20 is stored, also for the rows decided before the migration.
- [x] The label in the panel (`panel.LABELS`, `research/export_features.py`) and the name `hit_3pct_5` in `tabular.py` and `panel.py` become `top20_20`.
  - Also in `research/`: `fwd_return_5`, `excess_return_5` and `hit_3pct_5` became `fwd_return_20`, `excess_return_20` and `top20_20`, and `walk_forward`'s gap is `HORIZON`, now 20. The panel's input `return_5` (the trailing 5-session return) is an input, not a label, and keeps its name.
  - The tabular deciders train on `top20_20` from this step, under new `model_name`s: `sklearn/logistic-top20_20-35`, `lightgbm/top20_20-35`, `tabicl/v2-90-sessions-top20_20`.
  - Every decider buys at P ≥ 0.35 (user, 2026-12-01; on the local database this gives 11 buy calls of 22 candidates on 2026-11-11, against 10 before): `BUY_THRESHOLD` and `verdict()` in `libs/decision/base.py` replace the 0.5 of the tabular and forecast deciders and the LLM's and Jev's own choice, which `input.model_decision` keeps. The LLM's prompt (`PROMPT_VERSION` 3) says the code buys at 0.35 and asks for a reason that explains the probability, so a buy call never quotes a reason written for a skip; Jev gives no reason.
  - Until step 3 the forecast deciders kept their own `HORIZON = 5` and `TARGET = 0.03` in `forecast.py`, and the LLM and Jev their 5-session prompts.

### 2. Weekly bars and the setup inputs
- [x] One `weekly_bars(daily) -> list[Bar]` (completed weeks only), used by the candidates and by the panel.
  - Built (2026-12-02) in `libs/decision/candidates.py`, on a `Bar` or a stored `Price` alike. A week is completed once t is its Friday or later: t's own week is left out on Monday to Thursday, so a week whose Friday is a holiday counts from the next week on (no calendar in the filter job). Each weekly bar is dated by its last session; the first week of the window may be partial.
- [x] The setup as values, not booleans: daily `macd_minus_signal`, `sessions_since_macd_cross`; weekly `w_macd`, `w_macd_hist`, `w_macd_hist_change`, `w_rsi14`, `w_close_location`, `w_volume_ratio`; plus one `entry_setup` flag (the rule above) for the prompts and the report.
  - The exact definitions (H2 and H3 are read on them): MACD is TA-Lib's `MACD(12, 26, 9)` (new `Indicators.macd`, absolute, not the PPO of #9 to #11), on the closes of the last `HISTORY_SESSIONS` (260) bars up to t, the window the panel replays, never the 60 `bars` of the candidate (the EMAs are recursive). `macd_minus_signal`, `w_macd`, `w_macd_hist` and `w_macd_hist_change` are divided by the close of t (of the last week for the weekly ones), so they compare across symbols; the rule reads only their signs. `sessions_since_macd_cross`: sessions since the last bar where MACD − signal went from ≤ 0 to > 0 (0 = on t), None without one in the window. `w_close_location`: (close − low) / (high − low) of the last week, None when the range is 0. `w_volume_ratio`: the last week's volume over the mean of the `VOLUME_WEEKS` (10) weeks before.
  - `entry_setup`: `sessions_since_macd_cross` ≤ `CROSS_SESSIONS` (2: a cross on t, t−1 or t−2; `≤` reproduces the exploration's 4.6 daily crosses a session among the candidates, 4.56 on the local panel, `<` gives 3.12) and `macd_minus_signal` > 0; `w_macd` < 0, `w_macd_hist` ≤ 0 and `w_macd_hist_change` > 0. A missing value fails it. Weekly MACD needs 34 weeks: the panel's first months (backfill from 2025-01-02) have none, so no `entry_setup` there.
- [x] In `panel.EXTRA` (tabular deciders, research export) and on `Candidate` (LLM, Jev, forecast).
  - A tuple of its own, `panel.SETUP` (the 8 values and `entry_setup` as 0 or 1), not appended to `EXTRA`: `research/` pins the 14 of step 4. `research/export_features.py` exports it. `Candidate` carries `weekly_bars` (the last `WEEKS` = 52), `setup` and `entry_setup`; the forecast deciders read their own bars and use none of it.
  - On the local database (2026-12-02, panel to 2026-11-30, 404 sessions): 84 candidate rows (score ≥ 40) meet `entry_setup`, 0.21 a session (the exploration: 68); seen only, not a result: 33.7% of the 83 labelled are `top20_20` against 22.6% of all candidates. The setup adds about 12 s to the 105 s of the whole panel.

### 3. Deciders
- [x] LLM and Jev: the question becomes `top20_20`; the prompt says to prefer the symbols with `entry_setup`, and explains it; the candidate carries 52 weekly bars beside the 60 daily ones; `PROMPT_VERSION` and `QUESTION_VERSION` bumped (texts at `libs/decision/llm.py` and `libs/decision/jev.py`).
- [x] LLM and Jev also get each candidate's **score of its last 20 sessions** and a **score trend** (user, 2026-11-30): whether the symbol is getting stronger or weaker by its score. A symbol whose score keeps **rising** is very promising (user, 2026-12-01): the prompt and Jev's question say to prefer it, as for `entry_setup`. The trend as numbers the prompt explains: the change of the score over 5 and over 20 sessions, and the slope of a straight line through the 20 scores, plus one word (`rising`, `flat`, `falling`) from a threshold fixed in the code. Source: `vn_stock_rankings` keeps a score only for the sessions the symbol passed the liquidity screen, and only since 2026-11-11, so a symbol has gaps and few sessions at first; the panel's `score` (`libs/decision/panel.py`, `build_panel`) is computed for every session from `vn_stock_prices` and has none. Use the panel's, or backfill `vn_stock_rankings`; decide when building. Bump `PROMPT_VERSION` and `QUESTION_VERSION` with it.
  - Built (2026-12-02): `PROMPT_VERSION` 4, `QUESTION_VERSION` 2. Jev's instructions hold the LLM's own question and field texts (`llm.QUESTION`, `llm.FIELDS`), so both probabilities mean the same event; the prompt says to prefer `entry_setup` and a rising score, neither required.
  - The scores are the panel's (`panel.score_history`: `build_panel` over the last 20 stored sessions up to t, about 3 s), so the filter job now reads `vn_stock_prices` (`DATABASE_URL`, `environment: production` in the workflow) when there is a candidate. None where the symbol was outside that session's universe, and for every symbol on a session `screen` would refuse. The replay reads today's stored bars, so a session whose bars were re-stored since (a dividend adjustment) gets the adjusted score, not the one `vn_stock_rankings` kept: on the local database 2026-11-30 differs from the stored score by at most 0.1 point, 2026-11-11 by 3.7 at the median. The 20 scores are thus on one price basis; the last one can differ slightly from the candidate's `score`.
  - `score_trend`: `change_5` (score of t minus 5 sessions before), `change_20` (minus the first of the 20, 19 sessions apart), `slope_20` (least-squares slope through the known scores, points per session; None with fewer than `MIN_SCORES` = 10), `trend` `rising` from `TREND_SLOPE` = +0.5 (+10 points over 20 sessions), `falling` from −0.5, else `flat`. The threshold is chosen, not measured.
- [x] Tabular (logistic, LightGBM, TabICL): trained on `top20_20` with the new inputs.
  - 44 inputs (`FEATURES` = the 35 and `panel.SETUP`), new `model_name`s: `sklearn/logistic-top20_20-44`, `lightgbm/top20_20-44`, `tabicl/v2-90-sessions-top20_20-44`.
- [x] Forecast (Chronos-2, TiRex-2, Kronos-base): they forecast one symbol's own path, so they cannot see the session's percentile; they answer with a **fixed threshold of +10%** (user, 2026-11-30: half of the +20% target; +5%, the median session cutoff, is too little for 20 sessions): probability = P(close of t+20 ≥ 1.10 × close of t), `TARGET_FORECAST = 0.10`. The base is the **close of t**, as `threshold()` in `libs/decision/forecast.py` takes it today: Chronos-2 and TiRex-2 forecast closes only and cannot give the open of t+1. So this probability has its own event, `hit10_20` (close of t+20 against close of t), stored next to `top20_20` and scored apart (step 5). The session cutoff of the top 20% varied from −6.9% to +24.7% (median +4.9%, above +10% in 20% of the sessions). The two are **different events, not nested**: `hit10_20` asks whether the close reaches 110% of the close of t, `top20_20` asks for the session rank from the open of t+1, so a symbol can meet either one without the other (+11% in a session whose cutoff is +15% is `hit10_20` only; +5% in one whose cutoff is +3% is `top20_20` only). **Buy when that probability ≥ 0.4** (user, 2026-11-30; replaced on 2026-12-01 by the shared `BUY_THRESHOLD = 0.35` of every decider, built with step 1), and step 9 also judges them by rank (the top K of a session). **20 daily steps** (user, 2026-11-30), on the same 260 daily bars of `vn-stock-history`, no weekly series for these three.
  - Built (2026-12-02): `HORIZON` and `TARGET` (`TARGET_FORECAST`) come from `outcome.py`; new `model_name`s `amazon/chronos-2-hit10_20`, `NX-AI/TiRex-2-hit10_20`, `NeoQuasar/Kronos-base-hit10_20`; the stored forecast is `quantiles_20` or `paths_20`. Kronos now samples 20 paths of 20 steps: its job's timeout goes from 45 to 60 minutes, still not measured on the runner (the live test, 4 series of 260 bars: Kronos 121 s, Chronos-2 7.5 s, TiRex-2 4.6 s on a Mac, 2026-12-02).

### 4. Message
- [ ] The step-7 messages (the overview and each buy call) show `entry_setup` per symbol.
- [ ] **Score colours** in every report (user, 2026-11-30), the same bands everywhere:

  | Score | Colour |
  |---|---|
  | under 20 | blue |
  | 20 to under 40 | red |
  | 40 to under 60 | yellow |
  | 60 to under 70 | light green |
  | 70 to under 80 | dark green |
  | 80 and more | purple |

  One function maps a score to its band (a lower bound belongs to the band it starts). The messages are plain text, without colour, so they show the band as a coloured mark before the score; light and dark green need two marks that read apart (for example 🟢 and 🟩), and none may be 🟢 while step 7's overview uses it for a buy call: choose them here.

### 5. Measure

Moved to [tech-debt.md](tech-debt.md) (user, 2026-12-01), with Phase 2 step 9: to build later.

- [ ] The Phase 2 step 9 report on `top20_20` (H1 to H4), per non-overlapping 20-session period, split by regime.
- [ ] Calibration and Brier score of each decider against **the event its probability is for**: `top20_20` for the LLM, Jev and the tabular deciders; `hit10_20` for the forecast deciders, never `top20_20` (a +5% return can be `top20_20` in a falling market and still miss +10%). Their `buy` is also counted on `top20_20` for H4, as a hit rate only.

### Later: exit rule (not planned yet, user 2026-11-30)
- [ ] Define a **distribution phase** before measuring it. Starting point, the project's own distribution day (`features.no_distribution_day`, indicator #21: a session that falls ≥ 3% on volume ≥ 1.5× the 20-session average); candidates for the phase: two such days within 5 sessions, or a weekly close under the 10-week average. To fix before the test, not after.
- [ ] The strategy return per `buy`: the exit rule applied to the daily bars from the open of t+1, against holding to t+20. The sale price must be one an order could get: a signal is known only once its close is printed, so it sells at the **open of the next session**; a signal on t+1 or t+2 sells at the close of t+3, the first price after the shares arrive. With no exit before, the sale at the **close of t+20** is fixed in advance: a signal first seen at the close of t+20 or later never moves it to t+21. Holding to t+20 sells at the close of t+20 too, as the label does. A −7% stop on the daily close did not help in the exploration.

## Open questions

None (2026-11-30).
