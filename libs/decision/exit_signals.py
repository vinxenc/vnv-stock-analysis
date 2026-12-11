"""Phase 7 step 2b (docs/plans/phase-7-exit-rule.md, "Decisions (user, 2026-12-11)"): eleven exit signals, and the
sale once K different ones have fired within WINDOW sessions from t+1. Every signal of session d reads the bars up to
d only; the sale follows step 2's timing (`exit_rule.sold`).

A distribution days, B red majority, C SMA20 broken on volume, D weekly low under the two weeks before, E overbought
(daily or weekly RSI), F bearish candle at a top, G daily MACD cross down, H swing low broken, I stalling, J weak
against the market, K bearish RSI divergence.
"""

import datetime as dt
from collections.abc import Collection, Hashable, Sequence
from typing import Protocol

from libs.analysis.features import _weekday_beside, week
from libs.analysis.patterns import PIVOT_SPAN, pivot_lows
from libs.constants import HISTORY_SESSIONS
from libs.decision.exit_rule import TOLERANCE, VOLUME_RATIO, VOLUME_SESSIONS, Sale, distribution_days, sold
from libs.decision.outcome import HORIZON
from libs.indicators import Indicators

K = 5  # user, 2026-12-11, from the firing rates only: 3 sold 92% of the holds early
WINDOW = 10  # sessions: the signals counted together, and the lookback of A, B, F, H, I, J
NAMES = tuple("ABCDEFGHIJK")
RED_MIN = 6  # B: red candles among the window's sessions from t+1
RSI_HIGH = 70  # E
SHADOW_BODY, SHADOW_RANGE = 2.0, 0.5  # F: an upper shadow at least 2x the body and half the day's range
WEAKNESS = 0.05  # J: the stock's WINDOW-session return this far under the index's
DIVERGENCE_WINDOW, DIVERGENCE_GAP, DIVERGENCE_RISE, DIVERGENCE_RSI_FLOOR = 40, 5, 0.01, 55  # K: #22 mirrored


class Bar(Protocol):
    date: dt.date
    open: float
    high: float
    low: float
    close: float
    volume: int


Events = dict[str, list[bool]]  # signal -> one flag per k of t+k, k = 0..HORIZON (k = 0 always False)


def _weekly(bars: Sequence[Bar]) -> dict[int, tuple[list[float], list[float]]]:
    """For each bar on which a week completes, the lows and closes of the completed weeks up to it. A week completes on
    its last bar when no weekday is left in it (`features.completed`'s calendar), else on the first bar of the next
    week (a holiday Friday). A first week that started before the first bar is left out."""
    groups: list[tuple[Hashable, list[int]]] = []
    for index, bar in enumerate(bars):
        key = week(bar.date)
        if groups and groups[-1][0] == key:
            groups[-1][1].append(index)
        else:
            groups.append((key, [index]))
    if groups and _weekday_beside(bars[0].date, -1, week):
        groups.pop(0)
    lows: list[float] = []
    closes: list[float] = []
    known: dict[int, tuple[list[float], list[float]]] = {}
    for n, (_, rows) in enumerate(groups):
        last = rows[-1]
        if _weekday_beside(bars[last].date, 1, week):
            if n + 1 == len(groups):
                break  # still open
            last = groups[n + 1][1][0]
        lows.append(min(bars[i].low for i in rows))
        closes.append(bars[rows[-1]].close)
        known[last] = (list(lows), list(closes))
    return known


def _bearish_divergence(close: list[float], rsi: list[float | None], earliest: int) -> bool:
    """K as of the last of `close`: pivot highs (pivot lows of the negated closes), H2 at `earliest` or later."""
    count = len(close)
    highs = [i for i in pivot_lows([-value for value in close]) if i >= count - DIVERGENCE_WINDOW]
    if not highs or highs[-1] < earliest:
        return False
    second = highs[-1]
    earlier = [i for i in highs if second - i >= DIVERGENCE_GAP]
    if not earlier:
        return False
    first = earlier[-1]
    r1, r2, now = rsi[first], rsi[second], rsi[-1]
    if r1 is None or r2 is None or now is None:
        return False
    return (
        close[second] >= close[first] * (1 + DIVERGENCE_RISE) - TOLERANCE
        and r2 < r1
        and r1 >= DIVERGENCE_RSI_FLOOR
        and close[-1] < close[second]
        and now < r2
    )


def exit_signals(bars: Sequence[Bar], t: int, engine: Indicators, market: Sequence[float | None]) -> Events:
    """The sessions t+1..t+HORIZON on which each signal fires. `bars[t + k]` is t+k (the caller checks the window is
    complete); `market` is the equal-weight index level on each bar's date (None where unknown). Only the last
    HISTORY_SESSIONS bars up to t, as the live run reads them, and the HORIZON after are used."""
    if t + HORIZON >= len(bars):
        raise ValueError(f"bars end before t+{HORIZON}")
    start = max(0, t + 1 - HISTORY_SESSIONS)
    w, m, t = bars[start : t + HORIZON + 1], market[start : t + HORIZON + 1], t - start
    open_, high, low, close = ([getattr(bar, f) for bar in w] for f in ("open", "high", "low", "close"))
    volume = [float(bar.volume) for bar in w]
    average = [
        sum(volume[d + 1 - VOLUME_SESSIONS : d + 1]) / VOLUME_SESSIONS if d + 1 >= VOLUME_SESSIONS else None
        for d in range(len(w))
    ]
    spike = [a is not None and a > 0 and v >= VOLUME_RATIO * a for v, a in zip(volume, average, strict=True)]
    dd = distribution_days(w)
    sma = engine.sma(close, 20)
    rsi = engine.rsi(close)
    line, signal, _ = engine.macd(close)
    patterns = engine.bearish_patterns(open_, high, low, close)
    weekly = _weekly(w)
    events: Events = {name: [False] * (HORIZON + 1) for name in NAMES}
    for k in range(1, HORIZON + 1):
        d = t + k
        first = max(t + 1, d + 1 - WINDOW)
        before = range(d - WINDOW, d) if d >= WINDOW else None  # the WINDOW sessions before d
        top = before is not None and high[d] >= max(high[i] for i in before)
        body, upper, span = abs(close[d] - open_[d]), high[d] - max(open_[d], close[d]), high[d] - low[d]
        shadow = span > 0 and upper >= SHADOW_BODY * body - TOLERANCE and upper >= SHADOW_RANGE * span - TOLERANCE
        lows, closes = weekly.get(d, ([], []))
        lead = max(0, d + 1 - DIVERGENCE_WINDOW - PIVOT_SPAN)  # K's pivots need PIVOT_SPAN bars before them
        weekly_rsi = engine.rsi(closes)[-1] if len(closes) > 14 else None
        fired = {
            "A": dd[d] and any(dd[first:d]),
            "B": sum(close[i] < open_[i] for i in range(first, d + 1)) >= RED_MIN,
            "C": sma[d - 1] is not None
            and sma[d] is not None
            and close[d - 1] >= sma[d - 1]
            and close[d] < sma[d]
            and spike[d],
            "D": len(lows) >= 3 and lows[-1] < min(lows[-3:-1]),
            "E": (rsi[d] is not None and rsi[d] > RSI_HIGH) or (weekly_rsi is not None and weekly_rsi > RSI_HIGH),
            "F": top and (shadow or any(flags[d] for flags in patterns.values())),
            "G": None not in (line[d - 1], signal[d - 1], line[d], signal[d])
            and line[d - 1] >= signal[d - 1]  # type: ignore[operator]
            and line[d] < signal[d],  # type: ignore[operator]
            "H": before is not None and close[d] < min(low[i] for i in before),
            "I": spike[d] and top and span > 0 and (close[d] - low[d]) / span < 0.5,
            "J": before is not None
            and m[d] is not None
            and m[d - WINDOW] is not None
            and close[d] / close[d - WINDOW] - 1 <= m[d] / m[d - WINDOW] - 1 - WEAKNESS + TOLERANCE,  # type: ignore[operator]
            "K": _bearish_divergence(close[lead : d + 1], rsi[lead : d + 1], t + 1 - lead),
        }
        for name, value in fired.items():
            events[name][k] = bool(value)
    return events


def signal_sale(bars: Sequence[Bar], t: int, events: Events, without: Collection[str] = (), k_min: int = K) -> Sale:
    """The sale once `k_min` different signals (`without` left out, for the reference runs) have fired within the
    WINDOW sessions up to t+k, all from t+1; else at the close of t+HORIZON. `k_min` other than K: firing rates only."""
    names = [name for name in NAMES if name not in without]
    for k in range(1, HORIZON):
        first = max(1, k + 1 - WINDOW)
        if sum(any(events[name][first : k + 1]) for name in names) >= k_min:
            return sold(bars, t, k, "signals")
    return sold(bars, t, None, "hold")
