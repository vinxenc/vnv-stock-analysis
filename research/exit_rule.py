"""Phase 7 step 2: the exit rule against holding to t+20, on the historical candidates (docs/plans/phase-7-exit-rule.md,
step 2; the rule in `libs/decision/exit_rule.py`). Three looks, in this order, each run once:

    DATABASE_URL=... uv run python -m research.exit_rule rates [panel_csv]    # how often each signal fires, no return
    DATABASE_URL=... uv run python -m research.exit_rule test [panel_csv]     # the sessions before HOLDOUT_START
    DATABASE_URL=... uv run python -m research.exit_rule holdout [panel_csv]  # the one look at the hold-out

panel_csv: `research/export_features.py`'s output (default out/features_step7.csv). The candidates are its rows with
`score >= MIN_SCORE` and a `fwd_return_20`; the bars are read from the same database.
"""

import csv
import datetime as dt
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean, median, quantiles

from libs.db import connect
from libs.decision import panel
from libs.decision.candidates import MIN_SCORE
from libs.decision.exit_rule import paired, sale
from libs.decision.measure import regimes
from libs.decision.outcome import HORIZON, MAX_MOVE
from libs.logger import LogxideLogger
from scripts.vn_stock_decision_report import _CHANGES

HOLDOUT_START = dt.date(2026, 9, 1)
LEGS = {"both": (True, True), "take_profit": (True, False), "distribution": (False, True)}  # the primary first
log = LogxideLogger("exit_rule")


class Call:
    """A candidate with its bars: `bars[t]` is its session, `bars[t + k]` the session t+k."""

    def __init__(self, row: dict, bars: list, t: int) -> None:
        self.date: dt.date = row["date"]
        self.entry_setup = row["entry_setup"] == "1"
        self.bars, self.t = bars, t
        self.entry = bars[t + 1].open
        self.hold = bars[t + HORIZON].close / self.entry - 1


def calls(panel_csv: Path, prices: panel.Prices) -> list[Call]:
    index = {symbol: {row.date: n for n, row in enumerate(rows)} for symbol, rows in prices.items()}
    found, mismatched = [], 0
    with panel_csv.open(encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if not row["score"] or float(row["score"]) < MIN_SCORE or not row["fwd_return_20"]:
                continue
            row["date"] = dt.date.fromisoformat(row["date"])
            call = Call(row, prices[row["symbol"]], index[row["symbol"]][row["date"]])
            mismatched += abs(call.hold - float(row["fwd_return_20"])) > 1e-6  # the bars changed since the export
            found.append(call)
    log.info(f"{panel_csv}: {len(found)} candidates (score >= {MIN_SCORE}) with an outcome")
    if mismatched:
        log.warning(f"{mismatched} candidates whose hold return differs from the panel's fwd_return_20")
    return found


def quarter(day: dt.date) -> str:
    return f"{day.year}Q{(day.month - 1) // 3 + 1}"


def rates(found: list[Call]) -> None:
    """How often each signal sells before t+20, by quarter: no return is read."""
    for leg, (take_profit, distribution) in LEGS.items():
        by_quarter: dict[str, Counter] = defaultdict(Counter)
        for call in found:
            reason = sale(call.bars, call.t, take_profit, distribution).reason
            for key in (quarter(call.date), "all"):
                by_quarter[key][reason] += 1
        for key, counts in sorted(by_quarter.items()):
            total = sum(counts.values())
            shares = ", ".join(f"{reason} {counts[reason] / total:.1%}" for reason in ("take_profit", "distribution"))
            log.info(f"{leg:<12} {key:<7} {total:>6} calls, sold early {1 - counts['hold'] / total:.1%} ({shares})")


def returns(found: list[Call], regime: dict[dt.date, bool | None]) -> None:
    """The paired difference against holding, per leg and population."""
    for leg, (take_profit, distribution) in LEGS.items():
        for population, members in (("candidates", found), ("entry_setup", [c for c in found if c.entry_setup])):
            per_session: dict[dt.date, list[float]] = defaultdict(list)
            by_regime: dict[bool | None, list[float]] = defaultdict(list)
            strategy, floors = [], 0
            for call in members:
                sold = sale(call.bars, call.t, take_profit, distribution)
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


def main(look: str = "", panel_csv: Path = Path("out/features_step7.csv")) -> int:
    if look not in ("rates", "test", "holdout"):
        log.error(f"unknown look {look!r}: rates, test or holdout")
        return 1
    engine = connect()
    prices = panel.load_prices(engine)
    with engine.connect() as connection:
        changes = [(day, float(change)) for day, change in connection.execute(_CHANGES, {"max_move": MAX_MOVE})]
    found = calls(panel_csv, prices)
    if look == "rates":
        rates(found)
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
    returns(inside, regimes(changes))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2], *map(Path, sys.argv[2:3])))
