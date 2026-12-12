# Phase 7 — Exit rule: when to sell a buy call

Status: **steps 2 and 2b done, both fail** (2026-12-11: eleven exit signals with k = 5 do not beat holding either; 2026-12-10: the exit rule does not beat holding to t+20 on the `test` sessions, so holding to t+20 stays the advice; the hold-out was not looked at. the last phase: moved out of Phase 6's "Later" by the user, 2026-12-03; first written 2026-11-30; distribution phase fixed and step 2's test written down before any run, user, 2026-12-10). Step 3 gathers the checks of the earlier phases that wait for outcomes (user, 2026-12-10). It measures the sale of the buy calls of [phase-6-20-session-horizon.md](phase-6-20-session-horizon.md); it never changes their label `top20_20`, which always holds to the close of t+20.

## Why

The system only recommends buys; whoever buys manages the sale (user, 2026-11-30). This phase asks whether a sale before t+20 does better than holding to t+20, measured apart from the label.

## Decisions (user, 2026-11-30, from Phase 6)

- **Exit rule** (strategy, not label): sell when the return from the entry reaches **+15% on a close** (75% of the +20% target), or when a **distribution phase** starts, whichever comes first; otherwise at the close of t+20. Never before the shares arrive (afternoon of t+3).

## Decisions (user, 2026-12-10)

- **Distribution phase: two distribution days within 5 sessions** (step 1). Not the weekly close under the 10-week average: a 20-session hold has about 4 weekly closes, and with the entry setup's weekly MACD below 0 many candidates are already under that average when bought, so it would sell at t+3. The details, fixed before any return is computed:
  - A **distribution day** is a session d whose close falls **≥ 3%** from the close of d−1 on a volume **≥ 1.5×** the average volume of the 20 sessions up to d, d included: the rule of indicator #21, but with the average of each day, as that day knew it (`features.no_distribution_day` takes one average, the newest, for all 10 sessions of its lookback, so it is not reused).
  - Only sessions from **t+1** count: a distribution day on t or before does not start a phase after the buy.
  - The phase **starts at the close of the second distribution day** when the first one is at most 4 sessions earlier (both inside the same 5 sessions); the sale follows the timing of step 2.
  - Once sold, the call is over: no re-entry, no phase that re-arms.

## Decisions (user, 2026-12-11): a second configuration, exit signals with k = 5

After step 2's fail, a wider rule, written down before any of its numbers (step 2b). No +15% take profit: its leg did not help in step 2. The call sells when **at least 5 different signals** below (k = 3 was written first; changed to 5 by the user on 2026-12-11 after the firing rates, before any return was read: 3 sold 91.6% of the holds early) have fired within the same 10 sessions, all from t+1 (sessions d−9 to d, none before t+1); the sale follows step 2's timing (the open after the close of d; the close of t+3 before the shares arrive; nothing moves the close of t+20). Each signal is read from the bars up to its session only, the volume average being the 20 sessions up to that day as in step 1.

- **A. Distribution days:** at least 2 distribution days (step 1's definition) within the 10 sessions; fires on the second.
- **B. Red majority:** at least 6 red candles (close < open) among the sessions of the 10 that are from t+1.
- **C. SMA20 broken on volume:** a cross, not a state: the close was at or above its SMA20 the session before and is below it on d, on a volume ≥ 1.5× the 20-session average.
- **D. Weekly low under the two weeks before:** when a week completes, its low is below the lows of both weeks before it. A week completes on its last session when no weekday (Monday to Friday, `features.completed`'s calendar) is left in it; when one is (a holiday Friday), it completes on the first session of the next week, so D can fire on that Monday, never on the Thursday before.
- **E. Overbought:** the daily RSI14 > 70 on d, or the weekly RSI14 > 70 on a week completed on d (one signal, either form).
- **F. Bearish candle at a top:** on d, TA-Lib's bearish engulfing, evening star, evening doji star, dark cloud cover, three black crows or shooting star, or a long upper shadow (upper shadow ≥ 2× the body and ≥ half the day's range); either way with d's high at or above the highest high of the 10 sessions before it. TA-Lib's definitions apply (its stars want a gap, rare on HOSE, hence the shadow rule).
- **G. Daily MACD cross down:** the MACD (12, 26, 9) line was at or above its signal the session before and is below it on d (the mirror of the entry setup).
- **H. Swing low broken:** the close of d is below the lowest low of the 10 sessions before it.
- **I. Stalling:** a volume ≥ 1.5× the 20-session average, a high at or above the highest high of the 10 sessions before, and a close in the lower half of the day's range.
- **J. Weak against the market:** the stock's return over the 10 sessions to d is at least 5 points below the equal-weight index's (`measure.regimes`' index).
- **K. Bearish RSI divergence:** the mirror of #22 on pivot highs of the close (3 sessions each side, so seen 3 sessions late): the latest pivot high H2 is from t+1, the pivot high H1 before it is at least 5 sessions earlier, within 40 sessions; H2's close ≥ 1% above H1's while its RSI14 is lower, with H1's RSI ≥ 55; and by d both the close and the RSI have turned down from H2.

## Checklist

### 1. Distribution phase
- [x] Define a **distribution phase** before measuring it (user, 2026-12-10): two distribution days within 5 sessions, see "Decisions (user, 2026-12-10)". The other candidate, a weekly close under the 10-week average, was not taken.

### 2. Strategy return
- [x] The strategy return per call (fail, 2026-12-10, see "Results"): the exit rule applied to the daily bars from the open of t+1, against holding to t+20. The sale price must be one an order could get: a signal is known only once its close is printed, so it sells at the **open of the next session**; a signal on t+1 or t+2 sells at the close of t+3, the first price after the shares arrive. With no exit before, the sale at the **close of t+20** is fixed in advance: a signal first seen at the close of t+20 or later never moves it to t+21. Holding to t+20 sells at the close of t+20 too, as the label does. A −7% stop on the daily close did not help in the exploration (its script and numbers were not kept). The +15% signal: the close of a session d from t+1 is at least 15% above the entry (the open of t+1); the sale is then at the open of d+1, below +15% if it gaps down. The test, fixed before it runs (user, 2026-12-10):
  - [x] **Population: the historical candidates**, not the buys: about 11 `buy` rows are stored and none since the forward test restarted (2026-12-04). Every row of the feature panel (`research/export_features.py`, today's scoring table) with `score >= MIN_SCORE` (30) and a `fwd_return_20`, which already leaves out a window with a one-day move beyond `outcome.MAX_MOVE` (an unrepaired ex-rights date). Run on a new CSV (`out/features_step7.csv`), never over the production one. Reported apart, for reference: the candidates with `entry_setup = 1`, the ones the deciders are told to prefer.
  - [x] **First, before any return: how often each signal fires** (2026-12-10, see "Results"). The share of the holds in which the +15% signal, the distribution phase and either one would sell before t+20, by quarter. It does not read a return against the hold, so it does not spoil the test; a rule that almost never fires (or always does) is reported as such before the returns.
  - [x] **The measure:** per call, the paired difference `strategy return − hold return` (both bought at the open of t+1; costs cancel, one round trip each). Per session, the mean over its calls; the mean of those, and its t-stat on non-overlapping sessions (every 20th session, averaged over the 20 offsets, as `research/walk_forward.nonoverlap_t`; amended before any return was read, 2026-12-10: blocks of 20 consecutive sessions were first written here, but the holds of one block run through the next). Also the median of the paired differences, the share of calls where the strategy did better, the 5th percentile of both returns, and the split by regime (equal-weight index above its 50-session average, `measure.regimes`), as Phase 6 reports.
  - [x] **Three legs**, the primary first: both signals (the rule of "Decisions"); +15% only; distribution phase only. Only the primary decides; the two legs say which signal does the work.
  - [x] **Hold-out:** (not looked at: the `test` look already fails, so the hold-out cannot change the answer and stays unseen for a later configuration) the sessions from 2026-09-01 are looked at once, after the earlier sessions, as in Phase 3. The `test` look ends where a hold would read a hold-out bar: its sessions have their t+20 before 2026-09-01 (as `walk_forward` stops; amended before any return was read, 2026-12-10). **Pass:** on the `test` sessions, the primary's mean paired difference over the sessions is above 0 with a non-overlapping t-stat ≥ 2, and on the hold-out its mean over the sessions is above 0 (about 2 or 3 sessions per offset there: no t-stat). **Fail:** holding to t+20 stays the advice; a changed rule is a new configuration, listed in "Results", and gets no second look at the hold-out. Not a clean hold-out: Phase 6's exploration saw every row up to 2026-11-27 (its −7% stop included), but this rule never ran on them; the split only keeps a changed rule from being fitted on the sessions that judge it.
  - [x] **Limits, reported with the numbers:** a sale at the open of a session that opens at the floor might not fill (assumed filled; the count is reported); a cash dividend under `MAX_MOVE` on an unrepaired ex-rights date before 2026-11-20 can look like a fall (to repair first if needed: `SESSIONS=<first ex-date>..<newest session> uv run python -m scripts.vn_stock_dividend_history`, see [phase-1-sql-screens.md](phase-1-sql-screens.md) Notes).
  - [x] **Code** (2026-12-10): the per-session distribution day, the phase and the sale of one call in `libs/decision/exit_rule.py` (pure functions on a symbol's bars, tests with the 95% gate; the daily report can reuse them if the rule passes); the run in `research/exit_rule.py`, committed with its output summary in "Results", never kept outside the repository.
  - [ ] ~~**After a pass only**~~ (no pass) (planned then, in its own PR): the daily report tells the holder of an open buy call when its exit signal fires.

### 2b. Exit signals, k = 5 (user, 2026-12-11)
- [x] **Code** (2026-12-11): the 11 signals and the k-of-11 sale in `libs/decision/exit_rule.py` (tested, the 95% gate), the bearish patterns in the `Indicators` interface next to the bullish ones; the looks of `research/exit_rule.py` gain this configuration.
- [x] **Rates first** (2026-12-11, see "Results"): the share of the holds each signal fires in, and the share the rule sells early, by quarter, before any return.
- [x] **Then the `test` look, then the hold-out once** (fail on the `test` look, 2026-12-11, see "Results"; the hold-out was not looked at), with step 2's measure, population and pass rule. Not clean: step 2's `test` look has already read these sessions with another rule, so the hold-out (never looked at) is the real test. Reported for reference only: the rule with k = 5 and each signal left out in turn (which signal does the work); no k other than 5 is tried on returns.

### 3. Forward-test review (user, 2026-12-10)
The checks of the earlier phases that wait for outcomes, gathered here; each keeps its full text in its plan. An answer to the 20-session question has its outcome 20 sessions later, and the forward test restarted on 2026-12-04: nothing is adjusted before its date, since a change midway breaks it. The numbers come from `scripts/vn_stock_decision_report.py`, run locally only (it names symbols).
- [ ] **Phase 2 step 9, measure then adjust** ([phase-2-llm-decision.md](phase-2-llm-decision.md), "9. Measure, then adjust"; in [tech-debt.md](tech-debt.md) from 2026-12-01): read the report once with real outcomes (the first about 2027-01-05); after about 60 sessions, set the buy threshold on the probability (0.35 now, one per decider if needed), `MIN_SCORE` (30 now), a cap on symbols per day if needed and the cost ceiling, and drop a decider that keeps losing on the same rows. Also then (user, 2026-12-10): whether the `buy` calls with a distribution day in the 10 sessions up to t (`no_distribution_day` = 0 in the stored input) do worse on `top20_20` than the others, against the session's base rate; only if they do, the LLM and Jev prompts are told to avoid them (a new prompt version). Not before: the prompts already carry the indicator and the bars, and a prompt change restarts the forward test.
- [ ] **Phase 6 H1 to H4** ([phase-6-20-session-horizon.md](phase-6-20-session-horizon.md), "Hypotheses"): one forward look after about 12 non-overlapping 20-session periods (about one year): the candidates, the entry setup and each decider's buys against the session's base rate on `top20_20`.
- [ ] **Phase 3 forward check** ([phase-3-logistic-regression-score.md](phase-3-logistic-regression-score.md), step 5): the live probabilities of the logistic and LightGBM deciders after about 3 months, with the same metrics, before anyone relies on them.
- [ ] **Phase 4 TiRex-2 forward check** ([phase-4-foundation-model-forecasts.md](phase-4-foundation-model-forecasts.md), "TiRex-2 forward test"): on `hit10_20`, after about 12 non-overlapping 20-session periods; go only if the non-overlapping t-stat ≥ 2 and the MAE of the step-20 median ≤ the random walk's. Built (2026-12-12): `scripts/vn_stock_decision_report.py` has a section "Forecasts on hit10_20" (`measure.forecast_stat`), per forecast decider (TiRex-2 and Chronos-2): the rank IC per session of the probability against `return_20` (Spearman, a session needs 2 rows that differ), averaged per 20-session period and over the periods (descriptive), with its t on every 20th session, whose outcomes do not overlap, averaged over the 20 offsets (PR #59 review: adjacent periods share most of their returns); the hit rate on `hit10_20` of the buys and of every row; and the MAE of the step-20 median (`input.quantiles_20` at level 0.5, as a move from `input.close`) against `move_20` (close of t+20 over close of t), next to the random walk's (a move of 0). Still open: the look itself.

## Open questions

1. ~~Which distribution phase (step 1)~~ Answered (user, 2026-12-10): two distribution days within 5 sessions, see "Decisions (user, 2026-12-10)".

## Results

### Step 2, firing rates (2026-12-10, before any return)

`uv run python -m research.exit_rule rates`, on the local database (bars to 2026-12-04) and its panel `out/features_step7.csv` (408 sessions, 2025-04-17 to 2026-12-04; `research/export_features.py` wrote it, then its look-ahead check stopped on a `KeyError: 4`, a separate issue). 16,052 candidates (score >= 30) with an outcome. Share of the holds that sell before t+20:

| Quarter | Calls | Both signals | of which +15% | of which distribution | +15% only | Distribution only |
|---|---|---|---|---|---|---|
| 2025Q2 | 2,700 | 15.5% | 14.4% | 1.1% | 14.4% | 1.5% |
| 2025Q3 | 4,452 | 29.4% | 26.9% | 2.5% | 27.2% | 3.5% |
| 2025Q4 | 1,971 | 19.6% | 13.0% | 6.6% | 13.3% | 7.9% |
| 2026Q1 | 2,455 | 21.9% | 15.3% | 6.6% | 15.6% | 8.4% |
| 2026Q2 | 1,842 | 8.7% | 7.5% | 1.2% | 7.5% | 1.2% |
| 2026Q3 | 1,772 | 6.6% | 5.8% | 0.8% | 5.8% | 1.1% |
| 2026Q4 | 860 | 9.4% | 2.3% | 7.1% | 2.3% | 7.2% |
| All | 16,052 | 18.7% | 15.4% | 3.3% | 15.6% | 4.1% |

The rule sells early in about one hold in five, mostly at +15%. The distribution phase is rare (4.1% alone, under 2% in four of the seven quarters), so the primary is close to "+15% only", and the distribution leg's numbers rest on few calls. Not a reason to change the definition: it was fixed before this run. The rates read the hold-out's sessions too (2026Q3 and Q4), and a +15% rate is itself a fact about the returns: a small peek, recorded here.

### Step 2, the `test` look (2026-12-10): fail

`uv run python -m research.exit_rule test`, local database, same panel. 13,902 candidates on 322 sessions, 2025-04-17 to 2026-07-31 (their t+20 before 2026-09-01). Paired difference `strategy − hold`; mean over the sessions, non-overlapping t-stat; "better" and "worse" are shares of calls (the rest equal, sold at t+20 either way); regimes are means over calls. Rerun on 2026-12-10 after both bounds were made inclusive despite float rounding (a close exactly +15% or −3% now counts, as defined): the same numbers at this precision.

| Leg | Population | Calls | Mean | t | Better | Worse | Mean return vs hold | p5 vs hold | Up / down market | Floor opens |
|---|---|---|---|---|---|---|---|---|---|---|
| both (primary) | candidates | 13,902 | +0.05% | +0.22 | 11.3% | 8.8% | +1.26% vs +1.35% | −15.4% vs −15.9% | −0.09% / −0.10% | 12 |
| both | entry_setup | 189 | −0.05% | +0.10 | 5.3% | 3.2% | −2.64% vs −2.55% | −17.3% vs −17.6% | +0.81% / −0.67% | 2 |
| +15% only | candidates | 13,902 | +0.02% | +0.18 | 9.6% | 7.4% | +1.26% vs +1.35% | −15.8% vs −15.9% | −0.07% / −0.13% | 0 |
| +15% only | entry_setup | 189 | +0.09% | +0.20 | 3.2% | 2.1% | −2.48% vs −2.55% | −17.6% vs −17.6% | +0.32% / −0.09% | 0 |
| distribution only | candidates | 13,902 | +0.04% | +0.39 | 2.2% | 2.0% | +1.34% vs +1.35% | −15.4% vs −15.9% | −0.02% / +0.04% | 12 |
| distribution only | entry_setup | 189 | −0.23% | −0.14 | 2.1% | 2.6% | −2.84% vs −2.55% | −17.3% vs −17.6% | +0.49% / −0.79% | 2 |

**Fail**: the primary's mean paired difference, averaged over the sessions, is +0.05% with a t-stat of +0.22, far under 2. Weighted by call instead, it even loses a little: +1.26% against +1.35%, about −0.09 points. Neither signal does better alone. Selling at +15% gives up as much on the calls that keep rising as it saves on the ones that fall back; the distribution phase fires too rarely to matter and trims the 5th percentile by only half a point. The hold-out (sessions from 2026-09-01) was not looked at. Holding to t+20 stays the advice, and the daily report gets no exit signal.

### Step 2b, firing rates (2026-12-11, before any return)

`uv run python -m research.exit_rule rates signals`, local database, the same panel and 16,052 candidates; it logs every number of this section (each signal's share and mean first session, then the early-sale share and the signal session's median and quartiles for k = 3 to 6, all without a return). Share of the holds in which each signal fires before t+20, and the mean session of its first firing:

| Signal | A | B | C | D | E | F | G | H | I | J | K |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Fires in | 6.3% | 73.0% | 14.2% | 58.3% | 53.8% | 57.5% | 84.2% | 51.3% | 36.6% | 58.3% | 18.4% |
| First at t+ | 10.3 | 10.9 | 8.6 | 11.2 | 3.9 | 6.7 | 8.4 | 10.4 | 6.7 | 10.1 | 11.0 |

**k = 3 sells early in 92.0% of the holds**, the signal at t+9 in the median (quartiles t+6 to t+11): with most signals common (G, the MACD cross down, in 84%; B, the red majority, in 73%), three of them within 10 sessions is almost certain, and the rule is close to "sell around t+9". For comparison only, from the same run and still no return read: k = 4 sells early in 76.2% (median t+10), k = 5 in 52.1% (t+11), k = 6 in 26.8% (t+12). Rerun on 2026-12-11 after two fixes from the review, before k was chosen again (it stays 5): the index of J was summed instead of compounded (J fired in 60.1% of the holds, k = 3 in 91.6%, k = 5 in 53.4%), and F's shadow bounds were not inclusive despite float rounding. Reported before the returns, as step 2b asks: the `test` look waits for the user's decision on k. These rates cover every candidate, the hold-out's (from 2026-09-01) included, as step 2's rates did: k = 5 was chosen knowing how often each k fires there, never what any k returns there; the hold-out's returns stay unread.

### Step 2b, the `test` look (2026-12-11): fail

`uv run python -m research.exit_rule test signals`, local database, k = 5. 13,902 candidates on 322 sessions, 2025-04-17 to 2026-07-31; same measure as step 2.

| Rule | Population | Calls | Mean (sessions) | t | Better | Worse | Mean return vs hold | p5 vs hold | Floor opens |
|---|---|---|---|---|---|---|---|---|---|
| k = 5 (primary) | candidates | 13,902 | −0.16% | −0.35 | 25.3% | 26.3% | +0.94% vs +1.35% | −13.3% vs −15.9% | 117 |
| k = 5 | entry_setup | 189 | +0.34% | +0.37 | 27.0% | 14.8% | −2.02% vs −2.55% | −13.9% vs −17.6% | 6 |

Each signal left out in turn, candidates (reference only): the mean stays between −0.18% and −0.05%, every t between −0.45 and −0.17; no signal's removal turns it positive. These are the numbers after the two review fixes (J's index compounded, F's shadow bounds inclusive); the first run, with the summed index, gave −0.16%, t −0.33, and the same verdict.

**Fail**: the primary loses a little against holding (−0.16% averaged over the sessions, t −0.35; per call +0.94% against +1.35%). It cuts the left tail (5th percentile −13.3% against −15.9%) but gives up as much on the calls that would have kept rising, as the +15% rule did in step 2. The `entry_setup` candidates gain a little, on 189 calls and a t of 0.37: no result. The hold-out was not looked at. Holding to t+20 stays the advice.
