# Phase 7 — Exit rule: when to sell a buy call

Status: **not planned yet** (the last phase: moved out of Phase 6's "Later" by the user, 2026-12-03; first written 2026-11-30). Nothing is built before its distribution phase is defined (step 1). Step 3 gathers the checks of the earlier phases that wait for outcomes (user, 2026-12-10). It measures the sale of the buy calls of [phase-6-20-session-horizon.md](phase-6-20-session-horizon.md); it never changes their label `top20_20`, which always holds to the close of t+20.

## Why

The system only recommends buys; whoever buys manages the sale (user, 2026-11-30). This phase asks whether a sale before t+20 does better than holding to t+20, measured apart from the label.

## Decisions (user, 2026-11-30, from Phase 6)

- **Exit rule** (strategy, not label): sell when the return from the entry reaches **+15% on a close** (75% of the +20% target), or when a **distribution phase** starts, whichever comes first; otherwise at the close of t+20. Never before the shares arrive (afternoon of t+3).

## Checklist

### 1. Distribution phase
- [ ] Define a **distribution phase** before measuring it. Starting point, the project's own distribution day (`features.no_distribution_day`, indicator #21: a session that falls ≥ 3% on volume ≥ 1.5× the 20-session average); candidates for the phase: two such days within 5 sessions, or a weekly close under the 10-week average. To fix before the test, not after.

### 2. Strategy return
- [ ] The strategy return per `buy`: the exit rule applied to the daily bars from the open of t+1, against holding to t+20. The sale price must be one an order could get: a signal is known only once its close is printed, so it sells at the **open of the next session**; a signal on t+1 or t+2 sells at the close of t+3, the first price after the shares arrive. With no exit before, the sale at the **close of t+20** is fixed in advance: a signal first seen at the close of t+20 or later never moves it to t+21. Holding to t+20 sells at the close of t+20 too, as the label does. A −7% stop on the daily close did not help in the exploration.

### 3. Forward-test review (user, 2026-12-10)
The checks of the earlier phases that wait for outcomes, gathered here; each keeps its full text in its plan. An answer to the 20-session question has its outcome 20 sessions later, and the forward test restarted on 2026-12-04: nothing is adjusted before its date, since a change midway breaks it. The numbers come from `scripts/vn_stock_decision_report.py`, run locally only (it names symbols).
- [ ] **Phase 2 step 9, measure then adjust** ([phase-2-llm-decision.md](phase-2-llm-decision.md), "9. Measure, then adjust"; in [tech-debt.md](tech-debt.md) from 2026-12-01): read the report once with real outcomes (the first about 2027-01-05); after about 60 sessions, set the buy threshold on the probability (0.35 now, one per decider if needed), `MIN_SCORE` (30 now), a cap on symbols per day if needed and the cost ceiling, and drop a decider that keeps losing on the same rows.
- [ ] **Phase 6 H1 to H4** ([phase-6-20-session-horizon.md](phase-6-20-session-horizon.md), "Hypotheses"): one forward look after about 12 non-overlapping 20-session periods (about one year): the candidates, the entry setup and each decider's buys against the session's base rate on `top20_20`.
- [ ] **Phase 3 forward check** ([phase-3-logistic-regression-score.md](phase-3-logistic-regression-score.md), step 5): the live probabilities of the logistic and LightGBM deciders after about 3 months, with the same metrics, before anyone relies on them.
- [ ] **Phase 4 TiRex-2 forward check** ([phase-4-foundation-model-forecasts.md](phase-4-foundation-model-forecasts.md), "TiRex-2 forward test"): on `hit10_20`, after about 12 non-overlapping 20-session periods; go only if the non-overlapping t-stat ≥ 2 and the MAE of the step-20 median ≤ the random walk's. The report does not compute these yet (it gives hit rates against the base rate and the Brier score on `hit10_20`), and `research/kronos_backtest.py` was never committed: before the look, add to `libs/decision/measure.py` the rank IC per session of TiRex-2's probability against `return_20`, its t-stat over non-overlapping 20-session periods, and the MAE of the step-20 median (`input.quantiles_20` at level 0.5, against `input.close`) next to the random walk's (forecast 0).

## Open questions

1. Which distribution phase (step 1): to answer before any test.
