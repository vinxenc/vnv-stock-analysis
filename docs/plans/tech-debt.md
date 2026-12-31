# Tech debt

Open items set aside to check and build later (user, 2026-12-01). Each one keeps its full text in its plan; this file only lists them. Tick an item here and in its plan when it is closed.

## Universe

- [x] **HNX symbols merged into HOSE, first HOSE session 2026-12-28** (done 2026-12-28; VNDirect lists 711 stocks on HOSE, none on HNX) ([phase-8-long-term-selection.md](phase-8-long-term-selection.md), "What the system has"): `data/hose_symbols.csv` has 711 symbols (299 from HNX, 6 new HOSE listings) and migration `0013` seeds the 305 new ones from 2024-01-02 (user, 2026-12-28). `MIN_COVERAGE` stays 0.9: asked for one session, a symbol DNSE has no bar for falls back to VNDirect, which gives a bar of volume 0 (711 of 711 on 2026-12-28). The merge came after the syncs of 2026-12-29..31, so migration `0014` seeds those sessions.
- [ ] **A long catch-up can store nothing** (found 2026-12-28): the source fallback is per request, not per day, so over a long span the symbols that trade rarely lack bars (86 to 89% of the 711 on the normal sessions of 2026-12-18..28; 94 and 95% over two sessions), and `refill` needs one session at `MIN_COVERAGE` to start.
- [x] **HNX history and the one-day limit** (found and closed 2026-12-28, user): HNX's band was 10%, so real one-day changes of the 299 stocks were read as ex-rights dates and 38.8% of the 20-session windows of the liquid ones were dropped, mostly the strong ones. `libs/decision/band.py` now gives the limit by symbol and day: 10.5% for them before 2026-12-28, 7.5% for everything else; the outcomes (SQL and Python), the panel's inputs (their ceiling days too) and the report's index use it. Not changed: the at-floor count of `libs/decision/exit_rule.py` keeps HOSE's 7% for every day.

## Dependencies

- [ ] **Remove the audit exception for `lightgbm`** (user, 2026-12-28): `.github/workflows/ci.yml` ignores CVE-2026-92786 (`lightgbm` up to 4.7.0, the newest version, no fix out). It needs a crafted model file and SHAP values; the repo trains its models in the run and does neither. When a fixed version is out, upgrade and drop `--ignore-vuln`. Until then, load no `lightgbm` model file from outside.

## Phase 2

- [x] **Step 8, the "Done when" checks** (closed by the user, 2026-12-03: run 47088681312 ran all eight deciders and the notify job green, the message arrived; the failure paths were not forced) ([phase-2-llm-decision.md](phase-2-llm-decision.md), "8. Workflow wiring"): the job `vn_stock_decision_notify` (#48) was to be checked with real `workflow_dispatch` runs: one row per candidate for each decider and the message arrives; a wrong OpenRouter key fails only the LLM and Jev jobs and the message still arrives with their columns empty; "Re-run failed jobs" then fills their rows and resends; a failed `vn_stock_analyze` sends nothing; a day with no score ≥ 40 stores and sends nothing. The open item "No retry workflow" is closed by the same checks. Seen so far: run 46649315223 (2026-12-01, on b3e552c, before #48) ran all eight deciders green.
- [x] **Step 9, measure then adjust** (moved to [phase-7-exit-rule.md](phase-7-exit-rule.md) step 3, user, 2026-12-10; the report is built, 2026-12-03, `scripts/vn_stock_decision_report.py`; reading it and adjusting wait for outcomes, about 2027-01 for the first, 60 sessions for an adjustment; the forward test restarted on 2026-12-04 with the new score and `MIN_SCORE` 30, and the report counts only answers from then) ([phase-2-llm-decision.md](phase-2-llm-decision.md), "9. Measure, then adjust"): the report per decider against the base rate and the baselines, calibration and Brier score, the buy threshold on the probability, `MIN_SCORE` and the cost ceiling. Phase 6 moves the label to `top20_20`, so the report is written for it ([phase-6-20-session-horizon.md](phase-6-20-session-horizon.md), step 5).

## Phase 6

- [x] **Step 5, measure** (built 2026-12-03 with the report of Phase 2 step 9, which reads it) ([phase-6-20-session-horizon.md](phase-6-20-session-horizon.md), "5. Measure"): the Phase 2 step 9 report on `top20_20` (H1 to H4) per non-overlapping 20-session period, split by regime; calibration and Brier score of each decider against the event its probability is for (`top20_20`, or `hit10_20` for the forecast deciders). Built together with Phase 2 step 9 above.
