# Tech debt

Open items set aside to check and build later (user, 2026-12-01). Each one keeps its full text in its plan; this file only lists them. Tick an item here and in its plan when it is closed.

## Universe

- [ ] **HNX symbols merged into HOSE, first HOSE session 2026-12-28** (user, 2026-12-18; date from the press, 2026-12-21) ([phase-8-long-term-selection.md](phase-8-long-term-selection.md), "What the system has"): update `data/hose_symbols.csv` (406 symbols, as of 2026-10-23) to the merged list. Every job reads it (dividend history, price retrieval, analyze), and `tests/migrations/test_migrations.py` checks the seeded prices against it: the new symbols have no seeded history, so that test, the price backfill and the Phase 8 sector CSV follow the update. Wait until after 2026-12-28 (user, 2026-12-21). Only 219 to 242 of the 299 HNX symbols have a bar per session (2026-12-11..18), so the merged list sits near `MIN_COVERAGE` (0.9) and the coverage gate needs a decision first.

## Phase 2

- [x] **Step 8, the "Done when" checks** (closed by the user, 2026-12-03: run 47088681312 ran all eight deciders and the notify job green, the message arrived; the failure paths were not forced) ([phase-2-llm-decision.md](phase-2-llm-decision.md), "8. Workflow wiring"): the job `vn_stock_decision_notify` (#48) was to be checked with real `workflow_dispatch` runs: one row per candidate for each decider and the message arrives; a wrong OpenRouter key fails only the LLM and Jev jobs and the message still arrives with their columns empty; "Re-run failed jobs" then fills their rows and resends; a failed `vn_stock_analyze` sends nothing; a day with no score ≥ 40 stores and sends nothing. The open item "No retry workflow" is closed by the same checks. Seen so far: run 46649315223 (2026-12-01, on b3e552c, before #48) ran all eight deciders green.
- [x] **Step 9, measure then adjust** (moved to [phase-7-exit-rule.md](phase-7-exit-rule.md) step 3, user, 2026-12-10; the report is built, 2026-12-03, `scripts/vn_stock_decision_report.py`; reading it and adjusting wait for outcomes, about 2027-01 for the first, 60 sessions for an adjustment; the forward test restarted on 2026-12-04 with the new score and `MIN_SCORE` 30, and the report counts only answers from then) ([phase-2-llm-decision.md](phase-2-llm-decision.md), "9. Measure, then adjust"): the report per decider against the base rate and the baselines, calibration and Brier score, the buy threshold on the probability, `MIN_SCORE` and the cost ceiling. Phase 6 moves the label to `top20_20`, so the report is written for it ([phase-6-20-session-horizon.md](phase-6-20-session-horizon.md), step 5).

## Phase 6

- [x] **Step 5, measure** (built 2026-12-03 with the report of Phase 2 step 9, which reads it) ([phase-6-20-session-horizon.md](phase-6-20-session-horizon.md), "5. Measure"): the Phase 2 step 9 report on `top20_20` (H1 to H4) per non-overlapping 20-session period, split by regime; calibration and Brier score of each decider against the event its probability is for (`top20_20`, or `hit10_20` for the forecast deciders). Built together with Phase 2 step 9 above.
