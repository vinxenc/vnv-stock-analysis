"""Phase 7's exit rule (docs/plans/phase-7-exit-rule.md, "Decisions" and step 2): when a call bought at the open of
t+1 sells before the close of t+20, and at which price. Plain functions on one symbol's daily bars, so
`research/exit_rule.py` measures it now and the daily report can reuse it if the rule passes.

- **Take profit**: a close at least TAKE_PROFIT above the entry.
- **Distribution day**: a close at least FALL below the one before, on a volume of at least VOLUME_RATIO times the mean
  of the VOLUME_SESSIONS volumes up to that day, that day included (indicator #21's rule, with each day's own average).
- **Distribution phase**: a distribution day from t+1 with another one from t+1 at most PHASE_SESSIONS - 1 sessions
  before it; it starts at the close of the second.
- **Sale**: a signal is known at its close, so the call sells at the next open; a signal before t+ARRIVAL sells at the
  close of t+ARRIVAL, when the shares have arrived (T+2.5). A signal on t+HORIZON moves nothing: the call sells at the
  close of t+HORIZON, as holding does.
"""

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from statistics import fmean, stdev
from typing import Literal, NamedTuple, Protocol

from libs.analysis.gates import CEILING, CEILING_TOLERANCE
from libs.decision.outcome import HORIZON

TAKE_PROFIT = 0.15
FALL = -0.03
VOLUME_RATIO = 1.5
VOLUME_SESSIONS = 20
PHASE_SESSIONS = 5
ARRIVAL = 3
TOLERANCE = 1e-9  # both bounds are inclusive: 10.0 -> 11.5 gives 0.1499999999999999 in floats
FLOOR = (1 - CEILING) * (1 + CEILING_TOLERANCE) - 1  # an open this far below the close before is at the floor

Reason = Literal["take_profit", "distribution", "signals", "hold"]


class Bar(Protocol):
    open: float
    close: float
    volume: int


class Sale(NamedTuple):
    session: int  # k of t+k, the session it sells on
    price: float
    reason: Reason
    signal: int | None  # k of the session whose close gave the signal
    at_floor: bool  # sold at an open at the floor, where an order might not fill

    def strategy_return(self, entry: float) -> float:
        return self.price / entry - 1


def distribution_days(bars: Sequence[Bar]) -> list[bool]:
    """Per bar, whether it is a distribution day; False while fewer than VOLUME_SESSIONS bars are known."""
    days = [False] * len(bars)
    for d in range(max(1, VOLUME_SESSIONS - 1), len(bars)):
        average = fmean(bar.volume for bar in bars[d + 1 - VOLUME_SESSIONS : d + 1])
        fell = bars[d].close / bars[d - 1].close - 1 <= FALL + TOLERANCE
        days[d] = average > 0 and fell and bars[d].volume >= VOLUME_RATIO * average
    return days


def sale(bars: Sequence[Bar], t: int, take_profit: bool = True, distribution: bool = True) -> Sale:
    """The sale of a call decided on bars[t], with bars[t + k] the session t+k up to k = HORIZON (the caller checks
    the window is complete, as `outcome` does). `take_profit` and `distribution` switch each signal, for the legs."""
    if t + HORIZON >= len(bars):
        raise ValueError(f"bars end before t+{HORIZON}")
    entry = bars[t + 1].open
    days = distribution_days(bars[: t + HORIZON + 1])
    for k in range(1, HORIZON):
        d = t + k
        reason: Reason | None = None
        if take_profit and bars[d].close / entry - 1 >= TAKE_PROFIT - TOLERANCE:
            reason = "take_profit"
        elif distribution and days[d] and any(days[max(t + 1, d + 1 - PHASE_SESSIONS) : d]):
            reason = "distribution"
        if reason is not None:
            return sold(bars, t, k, reason)
    return sold(bars, t, None, "hold")


def sold(bars: Sequence[Bar], t: int, k: int | None, reason: Reason) -> Sale:
    """The sale after a signal at the close of t+k (k < HORIZON), or at the close of t+HORIZON without one."""
    if k is None:
        return Sale(HORIZON, bars[t + HORIZON].close, reason, None, False)
    if k < ARRIVAL:
        return Sale(ARRIVAL, bars[t + ARRIVAL].close, reason, k, False)
    d = t + k
    at_floor = bars[d + 1].open / bars[d].close - 1 <= FLOOR
    return Sale(k + 1, bars[d + 1].open, reason, k, at_floor)


class Paired(NamedTuple):
    sessions: int
    mean: float  # mean over sessions of the session's mean paired difference
    t: float | None  # its t-stat on non-overlapping sessions, None when no offset has a spread


def paired(per_session: Mapping[dt.date, Sequence[float]]) -> Paired:
    """`per_session`: the paired differences (strategy - hold) of each session's calls. The t-stat is the one of
    `research/walk_forward.nonoverlap_t`: on every HORIZON-th session, whose holds do not overlap, averaged over the
    HORIZON offsets (an offset with fewer than 2 sessions or no spread is left out)."""
    days = sorted(day for day, values in per_session.items() if values)
    means = [fmean(per_session[day]) for day in days]
    stats = []
    for offset in range(HORIZON):
        x = means[offset::HORIZON]
        spread = stdev(x) if len(x) > 1 else 0.0
        if spread > 0:
            stats.append(fmean(x) / (spread / math.sqrt(len(x))))
    return Paired(len(means), fmean(means) if means else math.nan, fmean(stats) if stats else None)
