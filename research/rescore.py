"""Phase 3 step 5 (a): the flipped score (`score_new`) against the old score and baseline 2, as fixed in
docs/plans/phase-3-logistic-regression-score.md, step 5 (a).

Usage: uv run --group research python -m research.rescore [--holdout] [old_csv] [new_csv]
Default: out/features_step4.csv (the old score) and out/features_step5a.csv (exported with the flipped table). Both
must hold the same rows: the table changes the scores, never the universe. The candidates stay `score >= MIN_SCORE` of
the old score. Without `--holdout`: the walk-forward months and the gate of the look. `--holdout` is the one look at
the hold-out: it refuses to run when the gate fails, and its pass rule is printed with the numbers. Run it once.
"""

import sys
from pathlib import Path

import pandas as pd

from libs.decision.candidates import MIN_SCORE
from libs.logger import LogxideLogger
from research.baselines import BASELINES
from research.walk_forward import POPULATIONS, evaluate, holdout, load, walk_forward

PREDICTORS = {"score_new": lambda _train, test: test["score_new"], **BASELINES}
log = LogxideLogger("rescore")


def merged(old_csv: Path, new_csv: Path) -> pd.DataFrame:
    old, new = load(old_csv), load(new_csv)
    new = new[["date", "symbol", "score"]].rename(columns={"score": "score_new"})
    df = old.merge(new, on=["date", "symbol"], how="outer", validate="one_to_one", indicator=True)
    assert (df.pop("_merge") == "both").all(), "the two exports hold different rows"
    assert (df["score"].isna() == df["score_new"].isna()).all(), "the coverage gate must not change"
    return df


def ic(frames: dict[str, pd.DataFrame]) -> dict[str, dict[str, dict]]:
    return {name: evaluate(frame) for name, frame in frames.items()}


def lines(reports: dict[str, dict[str, dict]], title: str) -> list[str]:
    out = [f"## {title}", "", "| predictor / population | rows | sessions | IC mean | IC t | lift mean | lift t |"]
    out.append("|---|---|---|---|---|---|---|")
    for name, report in reports.items():
        for population in POPULATIONS:
            r = report[population]
            out.append(
                f"| {name} / {population} | {r['rows']:,} | {r['sessions']} | {r['ic_mean']:.4f} | {r['ic_t']:.2f}"
                f" | {r['lift_mean']:.4f} | {r['lift_t']:.2f} |"
            )
    return [*out, ""]


def beats(reports: dict[str, dict[str, dict]], others: list[str], above_zero: bool) -> bool:
    """`score_new`'s mean IC is above each of `others` (and 0 when asked) on both populations."""
    return all(
        reports["score_new"][population]["ic_mean"]
        > max([reports[o][population]["ic_mean"] for o in others] + [0] * above_zero)
        for population in POPULATIONS
    )


def main(look: bool, old_csv: Path, new_csv: Path, output_md: Path) -> int:
    df = merged(old_csv, new_csv)
    new_candidates = (df["score_new"] >= MIN_SCORE).groupby(df["date"]).sum()
    out = [
        f"Rows with `score_new >= {MIN_SCORE}` per session: median {new_candidates.median()}, min "
        f"{new_candidates.min()} (old score: median {(df['score'] >= MIN_SCORE).groupby(df['date']).sum().median()})",
        "",
    ]
    walk = ic({name: walk_forward(df, fp) for name, fp in PREDICTORS.items()})
    gate = beats(walk, ["score"], above_zero=False)
    out += lines(walk, "Walk-forward test months (not a clean test: the flips were read from them)")
    out += [
        f"Gate of the look (`score_new`'s IC above the old score's, both populations): {'open' if gate else 'closed'}",
        "",
    ]
    if look:
        if not gate:
            log.error("the gate is closed: no look at the hold-out")
            return 1
        held = ic({name: holdout(df, fp) for name, fp in PREDICTORS.items()})
        passed = beats(held, ["score", "equal_weight"], above_zero=True)
        out += lines(held, "Hold-out, the one look (sessions from 2026-09-01)")
        out += [
            f"Pass rule (IC above 0 and above both baselines, on both populations): {'PASS' if passed else 'FAIL'}",
            "",
        ]
    output_md.write_text("\n".join(out) + "\n", encoding="utf-8")
    log.info(f"written to {output_md}")
    return 0


if __name__ == "__main__":
    look = "--holdout" in sys.argv
    paths = [Path(arg) for arg in sys.argv[1:] if not arg.startswith("--")]
    paths += [Path("out") / name for name in ("features_step4.csv", "features_step5a.csv")[len(paths) :]]
    sys.exit(main(look, paths[0], paths[1], Path("out/rescore_holdout.md" if look else "out/rescore.md")))
