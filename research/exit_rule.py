"""Phase 7 steps 2 and 2b: an exit rule against holding to t+20, on the historical candidates
(docs/plans/phase-7-exit-rule.md; the rules in `libs/decision/exit_rule.py` and `exit_signals.py`). Per configuration,
three looks, in this order, each run once:

    DATABASE_URL=... uv run python -m research.exit_rule rates [config] [panel_csv]    # how often it fires, no return
    DATABASE_URL=... uv run python -m research.exit_rule test [config] [panel_csv]     # the t+20 before HOLDOUT_START
    DATABASE_URL=... uv run python -m research.exit_rule holdout [config] [panel_csv]  # the one look at the hold-out

config: `step2` (default: +15% and the distribution phase, with its two legs) or `signals` (step 2b: k = 5 of the 11
exit signals, then each signal left out in turn, for reference).

panel_csv: `research/export_features.py`'s output (default out/features_step7.csv). The candidates are its rows with
`score >= MIN_SCORE` and a `fwd_return_20`; the bars are read from the same database.
"""

import csv
import datetime as dt
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from itertools import accumulate
from pathlib import Path
from statistics import fmean, median, quantiles

from libs.db import connect
from libs.decision import panel
from libs.decision.candidates import MIN_SCORE
from libs.decision.exit_rule import Sale, paired, sale
from libs.decision.exit_signals import NAMES, Events, exit_signals, signal_sale
from libs.decision.measure import regimes
from libs.decision.outcome import HORIZON, MAX_MOVE
from libs.indicators import TalibIndicators
from libs.logger import LogxideLogger
from scripts.vn_stock_decision_report import _CHANGES

HOLDOUT_START = dt.date(2026, 9, 1)
ENGINE = TalibIndicators()
K_COMPARED = (3, 4, 5, 6)  # `rates signals` only
log = LogxideLogger("exit_rule")


class Call:
    """A candidate with its bars: `bars[t]` is its session, `bars[t + k]` the session t+k; `market` the equal-weight
    index level on each bar's date."""

    def __init__(self, row: dict, bars: list, t: int, market: list[float | None]) -> None:
        self.date: dt.date = row["date"]
        self.entry_setup = row["entry_setup"] == "1"
        self.bars, self.t, self.market = bars, t, market
        self.entry = bars[t + 1].open
        self.hold = bars[t + HORIZON].close / self.entry - 1
        self._events: Events | None = None

    @property
    def events(self) -> Events:
        """Step 2b's signals, computed once."""
        if self._events is None:
            self._events = exit_signals(self.bars, self.t, ENGINE, self.market)
        return self._events


Leg = Callable[[Call], Sale]
CONFIGS: dict[str, dict[str, Leg]] = {  # the primary leg first
    "step2": {
        "both": lambda c: sale(c.bars, c.t, True, True),
        "take_profit": lambda c: sale(c.bars, c.t, True, False),
        "distribution": lambda c: sale(c.bars, c.t, False, True),
    },
    "signals": {
        "k5": lambda c: signal_sale(c.bars, c.t, c.events),
        **{f"without_{n}": lambda c, n=n: signal_sale(c.bars, c.t, c.events, {n}) for n in NAMES},
    },
}


def calls(panel_csv: Path, prices: panel.Prices, levels: dict[dt.date, float]) -> list[Call]:
    index = {symbol: {row.date: n for n, row in enumerate(rows)} for symbol, rows in prices.items()}
    market = {symbol: [levels.get(row.date) for row in rows] for symbol, rows in prices.items()}
    found, mismatched = [], 0
    with panel_csv.open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if not row["score"] or float(row["score"]) < MIN_SCORE or not row["fwd_return_20"]:
                continue
            row["date"] = dt.date.fromisoformat(row["date"])
            symbol = row["symbol"]
            call = Call(row, prices[symbol], index[symbol][row["date"]], market[symbol])
            mismatched += abs(call.hold - float(row["fwd_return_20"])) > 1e-6  # the bars changed since the export
            found.append(call)
    log.info(f"{panel_csv}: {len(found)} candidates (score >= {MIN_SCORE}) with an outcome")
    if mismatched:
        log.warning(f"{mismatched} candidates whose hold return differs from the panel's fwd_return_20")
    return found


def quarter(day: dt.date) -> str:
    return f"{day.year}Q{(day.month - 1) // 3 + 1}"


def rates(found: list[Call], config: str) -> None:
    """How often each leg sells before t+20, by quarter (step 2b: the primary only, and each signal's share of the
    holds it fires in before t+20): no return is read."""
    legs = CONFIGS[config] if config == "step2" else dict(list(CONFIGS[config].items())[:1])
    for leg, rule in legs.items():
        by_quarter: dict[str, Counter] = defaultdict(Counter)
        for call in found:
            reason = rule(call).reason
            for key in (quarter(call.date), "all"):
                by_quarter[key][reason] += 1
        for key, counts in sorted(by_quarter.items()):
            total = sum(counts.values())
            shares = ", ".join(f"{reason} {n / total:.1%}" for reason, n in sorted(counts.items()) if reason != "hold")
            log.info(f"{leg:<12} {key:<7} {total:>6} calls, sold early {1 - counts['hold'] / total:.1%} ({shares})")
    if config == "signals":
        by_quarter = defaultdict(Counter)
        for call in found:
            for key in (quarter(call.date), "all"):
                by_quarter[key]["calls"] += 1
                by_quarter[key].update(name for name, flags in call.events.items() if any(flags[1:HORIZON]))
        for key, counts in sorted(by_quarter.items()):
            shares = ", ".join(f"{name} {counts[name] / counts['calls']:.1%}" for name in NAMES)
            log.info(f"signals      {key:<7} {counts['calls']:>6} calls, fired before t+20 in: {shares}")
        if not found:
            log.info("signals      no calls: no timing")
            return
        firsts = {name: [k for c in found if (k := first_firing(c.events[name])) is not None] for name in NAMES}
        means = (f"{n} {fmean(firsts[n]):.1f}" if firsts[n] else f"{n} none" for n in NAMES)
        log.info("signals      first firing, mean session t+: " + ", ".join(means))
        for k_min in K_COMPARED:  # still no return: how often and when other k would sell, for the choice of k
            early = sorted(s for c in found if (s := signal_sale(c.bars, c.t, c.events, k_min=k_min).signal))
            if not early:
                log.info(f"signals      k = {k_min}: never sells early")
                continue
            log.info(
                f"signals      k = {k_min}: sold early {len(early) / len(found):.1%}, signal at t+{median(early)}"
                f" in the median (quartiles t+{early[len(early) // 4]} to t+{early[3 * len(early) // 4]})"
            )


def first_firing(flags: list[bool]) -> int | None:
    """The first session t+k, k < HORIZON, on which a signal fires."""
    return next((k for k in range(1, HORIZON) if flags[k]), None)


def returns(found: list[Call], regime: dict[dt.date, bool | None], config: str) -> None:
    """The paired difference against holding, per leg and population."""
    for leg, rule in CONFIGS[config].items():
        for population, members in (("candidates", found), ("entry_setup", [c for c in found if c.entry_setup])):
            per_session: dict[dt.date, list[float]] = defaultdict(list)
            by_regime: dict[bool | None, list[float]] = defaultdict(list)
            strategy, floors = [], 0
            for call in members:
                sold = rule(call)
                strategy.append(sold.strategy_return(call.entry))
                difference = strategy[-1] - call.hold
                per_session[call.date].append(difference)
                by_regime[regime.get(call.date)].append(difference)
                floors += sold.at_floor
            if not members:
                log.info(f"{leg:<12} {population:<11} no calls")
                continue
            differences = [d for values in per_session.values() for d in values]
            stat = paired(per_session)
            t = "none" if stat.t is None else f"{stat.t:+.2f}"
            # quantiles() needs 2 values: a population of one call has no 5th percentile
            p5 = (
                "none"
                if len(members) < 2
                else " vs ".join(
                    f"{quantiles(values, n=20)[0]:+.4f}" for values in (strategy, [c.hold for c in members])
                )
            )
            up, down = (f"{fmean(by_regime[r]):+.4f}" if by_regime[r] else "none" for r in (True, False))
            log.info(
                f"{leg:<12} {population:<11} {len(members)} calls, {stat.sessions} sessions: mean {stat.mean:+.4f}"
                f" (t {t}), median {median(differences):+.4f},"
                f" better {fmean(d > 0 for d in differences):.1%}, worse {fmean(d < 0 for d in differences):.1%};"
                f" mean return {fmean(strategy):+.4f} vs hold {fmean(c.hold for c in members):+.4f};"
                f" p5 {p5}; up market {up}, down {down}; sold at a floor open {floors}"
            )


def main(look: str = "", config: str = "step2", panel_csv: Path = Path("out/features_step7.csv")) -> int:
    if look not in ("rates", "test", "holdout") or config not in CONFIGS:
        log.error(f"unknown look {look!r} or config {config!r}: rates, test or holdout; {', '.join(CONFIGS)}")
        return 1
    engine = connect()
    prices = panel.load_prices(engine)
    with engine.connect() as connection:
        changes = [(day, float(change)) for day, change in connection.execute(_CHANGES, {"max_move": MAX_MOVE})]
    compounded = accumulate((1 + change for _, change in changes), lambda level, step: level * step)  # as `regimes`
    levels = dict(zip((day for day, _ in changes), compounded, strict=True))
    found = calls(panel_csv, prices, levels)
    if look == "rates":
        rates(found, config)
        return 0
    # `test` ends where a hold would read a hold-out bar: its t+20 before HOLDOUT_START, as `walk_forward` stops
    if look == "holdout":
        inside = [c for c in found if c.date >= HOLDOUT_START]
    else:
        inside = [c for c in found if c.bars[c.t + HORIZON].date < HOLDOUT_START]
    if not inside:
        log.error(f"{look}: no candidate in this look")
        return 1
    log.info(f"{look}: {len(inside)} candidates, {min(c.date for c in inside)} to {max(c.date for c in inside)}")
    returns(inside, regimes(changes), config)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3], *map(Path, sys.argv[3:4])))
