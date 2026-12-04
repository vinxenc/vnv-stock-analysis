# Phase 7 — Exit rule: when to sell a buy call

Status: **not planned yet** (the last phase: moved out of Phase 6's "Later" by the user, 2026-12-03; first written 2026-11-30). Nothing is built before its distribution phase is defined (step 1). It measures the sale of the buy calls of [phase-6-20-session-horizon.md](phase-6-20-session-horizon.md); it never changes their label `top20_20`, which always holds to the close of t+20.

## Why

The system only recommends buys; whoever buys manages the sale (user, 2026-11-30). This phase asks whether a sale before t+20 does better than holding to t+20, measured apart from the label.

## Decisions (user, 2026-11-30, from Phase 6)

- **Exit rule** (strategy, not label): sell when the return from the entry reaches **+15% on a close** (75% of the +20% target), or when a **distribution phase** starts, whichever comes first; otherwise at the close of t+20. Never before the shares arrive (afternoon of t+3).

## Checklist

### 1. Distribution phase
- [ ] Define a **distribution phase** before measuring it. Starting point, the project's own distribution day (`features.no_distribution_day`, indicator #21: a session that falls ≥ 3% on volume ≥ 1.5× the 20-session average); candidates for the phase: two such days within 5 sessions, or a weekly close under the 10-week average. To fix before the test, not after.

### 2. Strategy return
- [ ] The strategy return per `buy`: the exit rule applied to the daily bars from the open of t+1, against holding to t+20. The sale price must be one an order could get: a signal is known only once its close is printed, so it sells at the **open of the next session**; a signal on t+1 or t+2 sells at the close of t+3, the first price after the shares arrive. With no exit before, the sale at the **close of t+20** is fixed in advance: a signal first seen at the close of t+20 or later never moves it to t+21. Holding to t+20 sells at the close of t+20 too, as the label does. A −7% stop on the daily close did not help in the exploration.

## Open questions

1. Which distribution phase (step 1): to answer before any test.
