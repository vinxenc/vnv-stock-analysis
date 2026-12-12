"""The measure of the deciders (Phase 2 step 9, on Phase 6's `top20_20`; docs/plans/phase-6-20-session-horizon.md,
"Hypotheses" and step 5). Plain Python on rows the script reads, so every number is tested without a database.

- **Rows**: only the answers to the 20-session question (`asks_top20_20`): the older ones answered +3% in 5 sessions,
  and migration 0012 filled their `hit` with `top20_20` too.
- **Label**: recomputed with the session's universe (`outcome.universe_labels`), never the stored `hit`, which is
  frozen after REFRESH_SESSIONS, so a hit and its session's base rate always come from the same bars.
- **Base rate**: the share of `top20_20` over the session's whole universe, computed, not taken as 20%.
- **Period**: consecutive blocks of HORIZON stored sessions, counted from the first session decided on the 20-session
  question, so a block never moves from one run to the next; a block counts once the t+20 of its last session is
  stored, so a short last block never weighs as much as a full one. The t-statistic is over the blocks: per block,
  the hit rate of the selection minus the mean base rate of its rows' sessions.
- **Regime**: up when the equal-weight index (the mean one-day change of every stored symbol within MAX_MOVE,
  compounded) is above its REGIME_SESSIONS-session average on t, from bars up to t only; None before that.
- **Forecasts** (Phase 4's go rule, on `hit10_20`): per session, the rank IC (Spearman) of a forecast decider's
  probability with `return_20` over its rows there; per period, the mean of its sessions' ICs, and their mean (both
  descriptive). Its t is on every HORIZON-th session, whose outcomes do not overlap, averaged over the HORIZON offsets
  (as `research/walk_forward.nonoverlap_t`): adjacent periods share most of their 20-session returns. The MAE of the
  step-20 median (`input.quantiles_20` at 0.5, as a move from the close of t) against `move_20`, next to the random
  walk's (a move of 0) on the same rows.
"""

import datetime as dt
import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate
from statistics import StatisticsError, correlation, fmean, stdev
from typing import NamedTuple

from libs.decision.candidates import CROSS_SESSIONS
from libs.decision.outcome import HORIZON

REGIME_SESSIONS = 50
TOP = 5  # the baseline "the top 5 by score"
BINS = 10  # calibration: probabilities in bins of 0.1
# The first version of each decider that answers the 20-session question (Phase 6 step 3).
LLM_PROMPT, JEV_QUESTION = 4, 2


def asks_top20_20(decider: str, model_name: str, prompt_version: int | None) -> bool:
    """Whether the answer is to the 20-session question: by the prompt version for the LLM and Jev, whose model names
    do not change with it, by the model name for the others."""
    match decider:
        case "llm":
            return (prompt_version or 0) >= LLM_PROMPT
        case "decision_model":
            return (prompt_version or 0) >= JEV_QUESTION
        case "tabular":
            return "top20_20" in model_name
        case "forecast":
            return model_name.endswith("-hit10_20")
    return False


@dataclass(frozen=True)
class Answer:
    """One decider's answer about one symbol on one session, with the session's outcome."""

    session: dt.date
    symbol: str
    key: str  # model_name, plus the prompt version for the LLM and Jev
    forecast: bool  # its probability is for hit10_20, not top20_20
    probability: float
    buy: bool
    hit: bool  # top20_20
    hit10_20: bool
    return_20: float  # from the open of t+1
    move_20: float  # close of t+20 over close of t, minus 1
    median: float | None  # a forecast decider's step-20 median, as a move from the close of t


@dataclass(frozen=True)
class Item:
    """One row of a selection: its session's period, regime and base rate, and whether it is a hit."""

    period: int
    up: bool | None
    base: float
    hit: bool


class Stat(NamedTuple):
    rows: int
    periods: int
    rate: float | None  # hit rate of the selection
    base: float | None  # mean base rate of its rows' sessions
    excess: float | None  # mean over the periods of (rate - base)
    t: float | None  # of the excess over the periods; None with fewer than 2 or no spread


def stat(items: Sequence[Item]) -> Stat:
    if not items:
        return Stat(0, 0, None, None, None, None)
    blocks: dict[int, list[Item]] = defaultdict(list)
    for item in items:
        blocks[item.period].append(item)
    excess = [fmean(i.hit for i in block) - fmean(i.base for i in block) for block in blocks.values()]
    return Stat(
        len(items), len(blocks), fmean(i.hit for i in items), fmean(i.base for i in items), fmean(excess), _t(excess)
    )


def _t(values: Sequence[float]) -> float | None:
    """The t of the mean; None with fewer than 2 values or no spread."""
    spread = stdev(values) if len(values) > 1 else 0.0
    return fmean(values) / (spread / math.sqrt(len(values))) if spread > 0 else None


class Forecast(NamedTuple):
    rows: int
    sessions: int  # with a rank IC: 2 rows or more, the probabilities and the returns not all equal
    periods: int
    ic: float | None  # mean over the periods of the mean rank IC of their sessions
    t: float | None  # of the IC on every HORIZON-th session, averaged over the offsets that have one
    buys: float | None  # hit10_20 rate of the buys
    every: float | None  # hit10_20 rate of every row
    mae: float | None  # of the step-20 median, on the rows that stored one
    walk: float | None  # of the random walk, on the same rows


def forecast_stat(answers: Sequence[Answer], position: dict[dt.date, int]) -> Forecast:
    """One forecast decider's rows; `position`: each session's index among the stored sessions, from the anchor."""
    sessions: dict[dt.date, list[Answer]] = defaultdict(list)
    for a in answers:
        sessions[a.session].append(a)
    ics: dict[int, list[float]] = defaultdict(list)  # by period
    offsets: dict[int, list[float]] = defaultdict(list)  # by position modulo HORIZON: outcomes that do not overlap
    for day, rows in sessions.items():
        try:
            ic = correlation([a.probability for a in rows], [a.return_20 for a in rows], method="ranked")
        except StatisticsError:  # fewer than 2 rows, or one side all equal: no rank IC that session
            continue
        ics[position[day] // HORIZON].append(ic)
        offsets[position[day] % HORIZON].append(ic)
    means = [fmean(values) for values in ics.values()]
    stats = [t for values in offsets.values() if (t := _t(values)) is not None]
    buys = [a.hit10_20 for a in answers if a.buy]
    scored = [a for a in answers if a.median is not None]
    return Forecast(
        rows=len(answers),
        sessions=sum(len(values) for values in ics.values()),
        periods=len(means),
        ic=fmean(means) if means else None,
        t=fmean(stats) if stats else None,
        buys=fmean(buys) if buys else None,
        every=fmean(a.hit10_20 for a in answers) if answers else None,
        mae=fmean(abs(a.median - a.move_20) for a in scored) if scored else None,
        walk=fmean(abs(a.move_20) for a in scored) if scored else None,
    )


def regimes(changes: Sequence[tuple[dt.date, float]]) -> dict[dt.date, bool | None]:
    """`changes`: (date, mean one-day change of the stored symbols), ascending. Up when the compounded index is above
    its average over the last REGIME_SESSIONS sessions, t included."""
    dates, moves = zip(*changes, strict=True) if changes else ((), ())
    index = list(accumulate((1 + move for move in moves), lambda level, step: level * step))
    return {
        day: index[n] > fmean(index[n + 1 - REGIME_SESSIONS : n + 1]) if n + 1 >= REGIME_SESSIONS else None
        for n, day in enumerate(dates)
    }


def calibration(
    probabilities: Sequence[float], events: Sequence[bool]
) -> tuple[float, list[tuple[int, int, float, float]]]:
    """The Brier score and, per non-empty bin of 0.1, (bin, rows, mean probability, hit rate)."""
    brier = fmean((p - e) ** 2 for p, e in zip(probabilities, events, strict=True))
    bins: dict[int, list[tuple[float, bool]]] = defaultdict(list)
    for p, e in zip(probabilities, events, strict=True):
        bins[min(int(p * BINS), BINS - 1)].append((p, e))
    return brier, [
        (n, len(rows), fmean(p for p, _ in rows), fmean(e for _, e in rows)) for n, rows in sorted(bins.items())
    ]


class Setup(NamedTuple):
    """What the report reads of a candidate, from the input the LLM or Jev stored."""

    score: float | None
    entry_setup: bool | None
    setup: dict[str, float | None]


def daily_cross_weekly_up(setup: dict[str, float | None]) -> bool:
    """H3: the daily part of the entry setup, with the weekly histogram already above 0."""
    age, gap, w_hist = setup.get("sessions_since_macd_cross"), setup.get("macd_minus_signal"), setup.get("w_macd_hist")
    return (
        age is not None and age <= CROSS_SESSIONS and gap is not None and gap > 0 and w_hist is not None and w_hist > 0
    )


def report(
    answers: Sequence[Answer],
    universe: dict[tuple[dt.date, str], tuple[bool, bool]],
    candidates: dict[tuple[dt.date, str], Setup],
    sessions: Sequence[dt.date],
    regime: dict[dt.date, bool | None],
    anchor: dt.date,
) -> str:
    """The report in Markdown. `answers`: the labelled answers to the 20-session question; `sessions`: every stored
    session, ascending; `anchor`: the first session decided on the 20-session question, where
    the periods start, labelled or not, so a bar stored late never moves them."""
    if not answers:
        return "# Deciders on top20_20\n\nNo answer to the 20-session question has an outcome yet.\n"
    hits: dict[dt.date, list[bool]] = defaultdict(list)
    for (t, _), known in universe.items():
        hits[t].append(known[0])
    base = {t: fmean(values) for t, values in hits.items()}
    position = {day: n for n, day in enumerate(sessions)}
    first = position[anchor]
    complete = (
        len(sessions) - HORIZON - first
    ) // HORIZON  # a block counts once the t+20 of its last session is stored
    answers = [a for a in answers if (position[a.session] - first) // HORIZON < complete]
    if not answers:
        return f"# Deciders on top20_20\n\nNo period of {HORIZON} sessions with outcomes is complete yet.\n"

    def item(session: dt.date, hit: bool) -> Item:
        return Item((position[session] - first) // HORIZON, regime.get(session), base[session], hit)

    picked = {(a.session, a.symbol): a.hit for a in answers}  # every candidate decided, with its label
    selections: dict[str, list[Item]] = {"every candidate (H1)": [item(t, hit) for (t, _), hit in picked.items()]}
    by_session: dict[dt.date, list[tuple[float, str, bool]]] = defaultdict(list)
    for (t, symbol), hit in picked.items():
        if (known := candidates.get((t, symbol))) and known.score is not None:
            by_session[t].append((known.score, symbol, hit))
    selections[f"top {TOP} by score"] = [
        item(t, hit)
        for t, rows in by_session.items()
        for _, _, hit in sorted(rows, key=lambda row: (-row[0], row[1]))[:TOP]  # never by the outcome
    ]
    setups = {key: c for key, c in candidates.items() if key in picked}
    selections["entry_setup (H2)"] = [item(t, picked[t, s]) for (t, s), c in setups.items() if c.entry_setup]
    selections["no entry_setup"] = [item(t, picked[t, s]) for (t, s), c in setups.items() if c.entry_setup is False]
    selections["daily cross, weekly histogram > 0 (H3)"] = [
        item(t, picked[t, s]) for (t, s), c in setups.items() if daily_cross_weekly_up(c.setup)
    ]
    keys = sorted({a.key for a in answers})
    for key in keys:
        selections[f"buy: {key} (H4)"] = [item(a.session, a.hit) for a in answers if a.key == key and a.buy]
    # The same rows for every decider (PR #51 review): a decider is due on a session between its first and last answer;
    # a row counts when every decider due on its session answered it, so a failed or partial run changes no comparison.
    span: dict[str, tuple[dt.date, dt.date]] = {}
    answered: dict[tuple[dt.date, str], set[str]] = defaultdict(set)
    for a in answers:
        low, high = span.get(a.key, (a.session, a.session))
        span[a.key] = (min(low, a.session), max(high, a.session))
        answered[a.session, a.symbol].add(a.key)
    common = {
        row for row, mine in answered.items() if all(k in mine for k, (lo, hi) in span.items() if lo <= row[0] <= hi)
    }
    same = {"every candidate (H1)": [item(t, picked[t, s]) for t, s in common]}
    for key in keys:
        same[f"buy: {key} (H4)"] = [
            item(a.session, a.hit) for a in answers if a.key == key and a.buy and (a.session, a.symbol) in common
        ]

    lines = [
        "# Deciders on top20_20",
        "",
        f"{len(picked)} candidate rows with an outcome, {len({a.session for a in answers})} sessions. Excess: per"
        f" period of {HORIZON} sessions, hit rate minus the sessions' base rate, averaged; t over the periods. Complete"
        " periods only: one counts once the outcome of its last session is known.",
        "",
        *_table(selections),
        "",
        "## On the same rows",
        "",
        f"{len(common)} candidate rows that every decider due on their session answered (one is due between its first"
        " and its last answer): the deciders against each other and every candidate on one population.",
        "",
        *_table(same),
    ]
    lines += ["", "## Calibration", "", "| Decider | Event | Rows | Brier | Bins (0.1 wide: rows, mean p, hit rate) |"]
    lines.append("|---|---|---|---|---|")
    for key in keys:
        mine = [a for a in answers if a.key == key]
        forecast = mine[0].forecast
        events = [a.hit10_20 if forecast else a.hit for a in mine]
        brier, bins = calibration([a.probability for a in mine], events)
        shown = "; ".join(f"{n / BINS:.1f}: {rows}, {p:.2f}, {_pct(rate)}" for n, rows, p, rate in bins)
        lines.append(f"| {key} | {'hit10_20' if forecast else 'top20_20'} | {len(mine)} | {brier:.3f} | {shown} |")
    if forecasts := sorted({a.key for a in answers if a.forecast}):
        since = {a.session: position[a.session] - first for a in answers}
        lines += [
            "",
            "## Forecasts on hit10_20",
            "",
            "Rank IC: per session, the Spearman correlation of the probability with `return_20` over the decider's rows"
            " (a session needs 2 rows that differ); per period, the mean of its sessions'; their mean. t: on every"
            f" {HORIZON}th session (outcomes that do not overlap), averaged over the {HORIZON} offsets. MAE: of the"
            " step-20 median as a move from the close of t, against `move_20`, next to the random walk's (a move of"
            " 0). Go (Phase 4): t >= 2 and MAE <= random walk.",
            "",
            "| Decider | Rows | Sessions | Periods | Rank IC | t | hit10_20, buys | hit10_20, every row | MAE, median |"
            " MAE, random walk | MAE <= random walk |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for key in forecasts:
            f = forecast_stat([a for a in answers if a.key == key], since)
            cells = [key, str(f.rows), str(f.sessions), str(f.periods), _num(f.ic), _num(f.t), _pct(f.buys)]
            mae = ["—" if v is None else f"{v:.2%}" for v in (f.mae, f.walk)]  # close: the go rule compares them
            beats = "—" if f.mae is None or f.walk is None else "yes" if f.mae <= f.walk else "no"  # unrounded
            lines.append("| " + " | ".join([*cells, _pct(f.every), *mae, beats]) + " |")
    return "\n".join(lines) + "\n"


def _table(selections: dict[str, list[Item]]) -> list[str]:
    lines = [
        "| Selection | Rows | Periods | Hit rate | Base rate | Excess | t | Excess, up | Excess, down |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, items in selections.items():
        whole = stat(items)
        up, down = (stat([i for i in items if i.up is flag]) for flag in (True, False))
        cells = [name, str(whole.rows), str(whole.periods), _pct(whole.rate), _pct(whole.base), _signed(whole.excess)]
        cells += [_num(whole.t), f"{_signed(up.excess)} ({up.rows})", f"{_signed(down.excess)} ({down.rows})"]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.1%}"


def _signed(value: float | None) -> str:
    return "—" if value is None else f"{value:+.1%}"


def _num(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"
