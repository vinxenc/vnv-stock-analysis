"""Phase 2 step 5: the TabICL backtest on the walk-forward of `research/walk_forward.py`, label `hit_3pct_5`. The
configuration and the go / no-go are fixed in docs/plans/phase-2-llm-decision.md, step 5, before this was run.

Usage: uv run --group research --group tabicl python -m research.tabicl_backtest [features_csv] [output_md]
Default: out/features_step4.csv (the production export of Phase 3 step 4) and out/tabicl_backtest.md; the predictions
go to out/tabicl_predictions.csv. The hold-out is not touched. About 35 minutes on 2 CPU threads.
"""

import sys
from pathlib import Path

import pandas as pd
import torch
from tabicl import TabICLClassifier

from libs.decision.panel import EXTRA
from libs.logger import LogxideLogger
from research.baselines import BASELINES, INPUTS, markdown
from research.walk_forward import evaluate, load, walk_forward

CONTEXT_SESSIONS = 90  # the last sessions of each training window
THREADS = 2
LABEL = "hit_3pct_5"
FEATURES = INPUTS + list(EXTRA)  # the 35 inputs of the kept hit_3pct_5 configuration, raw
MOST_MONTHS = 6  # of the 10 test months
log = LogxideLogger("tabicl_backtest")


def fit_predict(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
    sessions = sorted(train["date"].unique())[-CONTEXT_SESSIONS:]
    context = train[train["date"].isin(sessions) & train[LABEL].notna()]
    model = TabICLClassifier(device="cpu", kv_cache=True, n_jobs=THREADS)
    model.fit(context[FEATURES].to_numpy(dtype=float), context[LABEL].astype(int).to_numpy())
    pred = pd.concat(
        pd.Series(model.predict_proba(rows[FEATURES].to_numpy(dtype=float))[:, 1], index=rows.index)
        for _, rows in test.groupby("date")
    )
    log.info(f"{str(test['date'].min())[:7]}: context {len(context)} rows, {len(test)} test rows")
    return pred.reindex(test.index)


def verdict(tabicl: dict, baselines: dict[str, dict]) -> list[str]:
    """The go / no-go of the plan, per population: lift t >= 2, Brier skill > 0 overall and in most months, lift
    above both baselines in most months."""
    lines, passed = [], True
    for population, report in tabicl.items():
        monthly = report["monthly"]
        best = pd.concat([b[population]["monthly"]["lift"] for b in baselines.values()], axis=1).max(axis=1)
        checks = {
            f"lift t {report['lift_t']:.2f} >= 2": report["lift_t"] >= 2,
            f"Brier skill {report['brier_skill']:.4f} > 0": report["brier_skill"] > 0,
            f"Brier skill > 0 in {int((monthly['brier_skill'] > 0).sum())} of {len(monthly)} months": (
                (monthly["brier_skill"] > 0).sum() >= MOST_MONTHS
            ),
            f"lift above both baselines in {int((monthly['lift'] > best).sum())} of {len(monthly)} months": (
                (monthly["lift"] > best).sum() >= MOST_MONTHS
            ),
        }
        passed &= all(checks.values())
        lines += [f"- {population}: " + "; ".join(f"{k} {'pass' if ok else 'FAIL'}" for k, ok in checks.items())]
    return [*lines, "", f"**Go / no-go on the test months: {'go' if passed else 'no-go'}.**"]


def main(features_csv: Path = Path("out/features_step4.csv"), output_md: Path = Path("out/tabicl_backtest.md")) -> None:
    torch.set_num_threads(THREADS)
    df = load(features_csv)
    baselines = {name: evaluate(walk_forward(df, fp)) for name, fp in BASELINES.items()}
    predicted = walk_forward(df, fit_predict)
    predicted[["date", "symbol", "month", "pred"]].to_csv(output_md.with_name("tabicl_predictions.csv"), index=False)
    tabicl = evaluate(predicted, probability=True)
    brier = {p: r["monthly"]["brier_skill"].round(4).to_dict() for p, r in tabicl.items()}
    out = ["# TabICL backtest, `hit_3pct_5`", "", markdown({"tabicl": tabicl, **baselines})]
    out += ["", f"Monthly Brier skill: {brier}", "", *verdict(tabicl, baselines)]
    output_md.write_text("\n".join(out) + "\n", encoding="utf-8")
    log.info(f"TabICL backtest written to {output_md}")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:3]))
