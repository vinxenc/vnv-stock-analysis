"""Phase 3 steps 3 and 4: L2 logistic regression and LightGBM, both labels, on the walk-forward of
`research/walk_forward.py`. The settings are fixed in docs/plans/phase-3-logistic-regression-score.md, step 3.

Usage: uv run --group research python -m research.models [--extra] [features_csv] [output_md]
       uv run --group research python -m research.models --check [--extra] [features_csv]
Default: out/features.csv and out/models.md, both models on the 21 inputs (step 3). `--extra` (step 4) adds both
models on the 21 + 14 inputs of `panel.EXTRA`, each compared with the primary; its defaults are out/features_step4.csv
and out/models_step4.md. The hold-out is not touched. macOS: LightGBM needs `brew install libomp`.

`--check` runs every configuration on `beat_median` with the labels shuffled within each session (AUC must be about
0.5) and with `excess_return_20` plus noise planted in place of one input (AUC must be high): it never reports a real
result.
"""

import sys
from collections.abc import Callable
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

from libs.decision.panel import EXTRA
from libs.logger import LogxideLogger
from research.baselines import BASELINES, INPUTS
from research.baselines import markdown as baseline_markdown
from research.walk_forward import HOLDOUT_START, auc, evaluate, load, split, walk_forward, zscore

C_GRID = (0.001, 0.01, 0.1, 1.0, 10.0)
INNER_MONTHS = 3  # the last 3 calendar months of each training window are its inner test months
LGB_PARAMS = {
    "objective": "binary",
    "learning_rate": 0.05,
    "num_leaves": 7,
    "min_data_in_leaf": 300,
    "bagging_fraction": 0.7,
    "bagging_freq": 1,
    "feature_fraction": 0.7,
    "seed": 0,
    "deterministic": True,
    "num_threads": 4,
    "verbosity": -1,
}
MAX_ROUNDS, PATIENCE = 500, 50
LABELS = ("beat_median", "top20_20")
MAIN_METRIC = {"beat_median": "ic", "top20_20": "lift"}
Fold = dict[str, object]
log = LogxideLogger("models")


def inner_folds(train: pd.DataFrame) -> list[tuple[pd.DataFrame, pd.DataFrame]]:
    """Inner walk-forward on the training window only, with the same HORIZON gap as the outer one."""
    months = train["date"].dt.to_period("M").unique()[-INNER_MONTHS:]
    return [split(train, m.start_time, (m + 1).start_time) for m in months]


def logistic(label: str, folds: list[Fold], inputs: list[str]) -> Callable[[pd.DataFrame, pd.DataFrame], pd.Series]:
    def fit(c: float, rows: pd.DataFrame) -> LogisticRegression:
        return LogisticRegression(C=c, max_iter=1000).fit(rows[inputs], rows[label])

    def predict(model: LogisticRegression, rows: pd.DataFrame) -> pd.Series:
        return pd.Series(model.predict_proba(rows[inputs])[:, 1], index=rows.index)

    def fit_predict(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
        # z-score over every row of a session, then drop the unlabelled ones, as the test rows are scored
        train = train.assign(**zscore(train, inputs))
        train = train[train[label].notna()]
        inner = inner_folds(train)
        loss = {
            c: np.mean([log_loss(te[label], predict(fit(c, tr), te), labels=[0, 1]) for tr, te in inner])
            for c in C_GRID
        }
        c = min(loss, key=loss.get)
        model = fit(c, train)
        folds.append(
            {
                "month": str(test["date"].min())[:7],
                "C": c,
                "train_auc": auc(predict(model, train), train[label]),
                **dict(zip(inputs, model.coef_[0], strict=True)),
            }
        )
        return predict(model, test.assign(**zscore(test, inputs)))

    return fit_predict


def lightgbm(label: str, folds: list[Fold], inputs: list[str]) -> Callable[[pd.DataFrame, pd.DataFrame], pd.Series]:
    """Rounds = the mean best round of the inner folds' early stopping; isotonic map fitted on their predictions.
    `pred` is the raw probability (rank metrics); the calibrated one is kept in `folds` for the Brier skill."""

    def fit_predict(train: pd.DataFrame, test: pd.DataFrame) -> pd.Series:
        train = train[train[label].notna()]
        rounds, inner_pred, inner_label = [], [], []
        for tr, te in inner_folds(train):
            fitted = lgb.Dataset(tr[inputs], tr[label])
            booster = lgb.train(
                LGB_PARAMS,
                fitted,
                MAX_ROUNDS,
                valid_sets=[lgb.Dataset(te[inputs], te[label], reference=fitted)],
                callbacks=[lgb.early_stopping(PATIENCE, verbose=False)],
            )
            rounds.append(booster.best_iteration)
            inner_pred.append(booster.predict(te[inputs], num_iteration=booster.best_iteration))
            inner_label.append(te[label].to_numpy())
        n = max(1, round(float(np.mean(rounds))))
        booster = lgb.train(LGB_PARAMS, lgb.Dataset(train[inputs], train[label]), n)
        iso = IsotonicRegression(y_min=0, y_max=1, out_of_bounds="clip")
        iso.fit(np.concatenate(inner_pred), np.concatenate(inner_label))
        raw = booster.predict(test[inputs])
        gain = booster.feature_importance("gain")
        folds.append(
            {
                "month": str(test["date"].min())[:7],
                "rounds": n,
                "train_auc": auc(pd.Series(booster.predict(train[inputs]), index=train.index), train[label]),
                "calibrated": iso.predict(raw),
                **dict(zip(inputs, gain / (gain.sum() or 1), strict=True)),  # a booster without a split has no gain
            }
        )
        return pd.Series(raw, index=test.index)

    return fit_predict


MODELS = {"logistic": logistic, "lightgbm": lightgbm}
PRIMARY = "logistic"  # each label's primary: logistic on the 21 inputs (plan, "Decisions")
# configuration -> (model, inputs). Step 3: the 21 inputs; step 4 (`--extra`) adds both models on the 21 + 14.
STEP3 = {"logistic": ("logistic", INPUTS), "lightgbm": ("lightgbm", INPUTS)}
STEP4 = {**STEP3, "logistic+14": ("logistic", INPUTS + list(EXTRA)), "lightgbm+14": ("lightgbm", INPUTS + list(EXTRA))}
Configs = dict[str, tuple[str, list[str]]]


def run(df: pd.DataFrame, model: str, label: str, inputs: list[str] = INPUTS) -> tuple[pd.DataFrame, list[Fold]]:
    folds: list[Fold] = []
    predicted = walk_forward(df, MODELS[model](label, folds, inputs))
    return predicted, folds


def calibration(predicted: pd.DataFrame, label: str) -> pd.DataFrame:
    """Deciles of predicted probability on the whole universe's test rows: mean prediction vs observed share."""
    rows = predicted[predicted[label].notna()]
    bins = pd.qcut(rows["pred"], 10, labels=False, duplicates="drop")
    return rows.groupby(bins).agg(pred=("pred", "mean"), observed=(label, "mean"), rows=(label, "size"))


def session_auc(predicted: pd.DataFrame, label: str) -> float:
    """Mean AUC within a session (sessions with both classes), so the market level of a session plays no part."""
    rows = predicted[predicted[label].notna() & predicted["pred"].notna()]
    per_session = rows.groupby("date").apply(lambda g: auc(g["pred"], g[label]) if g[label].nunique() == 2 else np.nan)
    return float(per_session.mean())


def volatility_check(df: pd.DataFrame, predicted: dict[str, pd.DataFrame], label: str) -> list[str]:
    """Pooled vs within-session AUC of each model and of `return_volatility` alone (universe), and the shares of
    +3% and -3% moves by its per-session quintile: whether a high AUC is the market level, volatility or a leak."""
    vol = walk_forward(df, lambda _train, test: test["return_volatility"])
    aucs = {m: (round(auc(p["pred"], p[label]), 3), round(session_auc(p, label), 3)) for m, p in predicted.items()}
    aucs["return_volatility alone"] = (round(auc(vol["pred"], vol[label]), 3), round(session_auc(vol, label), 3))
    vol = vol.dropna(subset=["pred", "fwd_return_20"])
    quintile = (vol.groupby("date")["pred"].rank(pct=True) * 5).clip(upper=4.999).astype(int) + 1
    shares = vol.groupby(quintile.rename("quintile")).agg(
        hit=("top20_20", "mean"),
        drop_10pct=("fwd_return_20", lambda r: (r <= -0.10).mean()),  # a 10% loss on the position (open of t+1)
        ret=("fwd_return_20", "mean"),
    )
    return [
        f"AUC on `{label}`, (pooled, within session), universe: {aucs}",
        "",
        "By `return_volatility` quintile:",
        "",
        *table(shares),
        "",
    ]


def table(frame: pd.DataFrame, digits: int = 4) -> list[str]:
    lines = ["| " + " | ".join([frame.index.name or "", *map(str, frame.columns)]) + " |"]
    lines.append("|---" * (len(frame.columns) + 1) + "|")
    for key, row in frame.astype(object).iterrows():
        lines.append(
            f"| {key} | " + " | ".join(f"{v:.{digits}f}" if isinstance(v, float) else str(v) for v in row) + " |"
        )
    return lines


def main(
    features_csv: Path = Path("out/features.csv"), output_md: Path = Path("out/models.md"), configs: Configs = STEP3
) -> None:
    df = load(features_csv)
    baselines = {name: evaluate(walk_forward(df, fp)) for name, fp in BASELINES.items()}
    out: list[str] = []
    for label in LABELS:
        metric, probability = MAIN_METRIC[label], label == "top20_20"
        reports, extra, calibrated = {}, {}, {}
        for name, (model, inputs) in configs.items():
            predicted, folds = run(df, model, label, inputs)
            reports[f"{name}[{label}]"] = evaluate(predicted, probability=probability)
            extra[name] = (predicted, folds)
            if model == "lightgbm":
                calibrated[name] = predicted.assign(pred=np.concatenate([f["calibrated"] for f in folds]))
            log.info(f"{name} on {label} done")
        out += [f"## Trained on `{label}`", "", baseline_markdown(reports)]
        for population in ("universe", "candidates"):
            monthly = pd.DataFrame(
                {
                    **{b: baselines[b][population]["monthly"][metric] for b in baselines},
                    **{m: r[population]["monthly"][metric] for m, r in reports.items()},
                }
            )
            best_baseline = monthly[list(baselines)].max(axis=1)
            beats = {m: f"{int((monthly[m] > best_baseline).sum())} of {len(monthly)}" for m in reports}
            out += [f"Months above both baselines on {metric}, {population}: {beats}", ""]
            primary = f"{PRIMARY}[{label}]"
            for other in reports:
                if other != primary:
                    t = {m: round(reports[m][population][f"{metric}_t"], 2) for m in (other, primary)}
                    better = int((monthly[other] > monthly[primary]).sum())
                    line = f"{other} vs the primary on {metric}, {population}: t {t}"
                    out += [f"{line}, better in {better} of {len(monthly)}", ""]
            if probability:
                skill = {m: round(float(reports[m][population]["brier_skill"]), 4) for m in reports}
                months = {m: int((reports[m][population]["monthly"]["brier_skill"] > 0).sum()) for m in reports}
                for name, frame in calibrated.items():
                    iso = evaluate(frame, probability=True)[population]
                    skill[f"{name}, isotonic"] = round(float(iso["brier_skill"]), 4)
                    months[f"{name}, isotonic"] = int((iso["monthly"]["brier_skill"] > 0).sum())
                out += [f"Brier skill, {population}: {skill}; months above 0: {months}", ""]
        if probability:
            out += volatility_check(df, {m: p for m, (p, _) in extra.items()}, label)
        for name, (predicted, folds) in extra.items():
            model, inputs = configs[name]
            fold_frame = pd.DataFrame(folds).set_index("month").drop(columns="calibrated", errors="ignore")
            test_auc = predicted.groupby("month").apply(lambda g, label=label: auc(g["pred"], g[label]))
            summary = fold_frame.drop(columns=inputs).assign(test_auc=test_auc)
            out += [f"### {name} on `{label}`: per fold", "", *table(summary), ""]
            train_auc, test_auc = summary["train_auc"].mean(), summary["test_auc"].mean()
            out += [f"Mean train AUC {train_auc:.4f}, test {test_auc:.4f}, gap {train_auc - test_auc:.4f}", ""]
            weights = fold_frame[inputs].T
            if model == "logistic":
                weights = pd.DataFrame(
                    {
                        "mean": weights.mean(axis=1),
                        "minority_folds": np.minimum((weights > 0).sum(axis=1), (weights < 0).sum(axis=1)),
                    }
                )
                unstable = list(weights.index[weights["minority_folds"] >= 3])
            else:
                weights = pd.DataFrame(
                    {
                        "mean_gain_share": weights.mean(axis=1),
                        "rank": weights.mean(axis=1).rank(ascending=False).astype(int),
                    }
                )
            weights.index.name = "input"
            out += [*table(weights), ""]
            if model == "logistic":
                out += [f"Unstable inputs (minority sign in 3 or more folds): {len(unstable)}, {unstable}", ""]
            out += ["Calibration (universe, deciles of raw `pred`):", "", *table(calibration(predicted, label)), ""]
            if name in calibrated:
                out += ["Calibration after isotonic:", "", *table(calibration(calibrated[name], label)), ""]
    output_md.write_text("\n".join(out) + "\n", encoding="utf-8")
    log.info(f"models written to {output_md}")


def check(features_csv: Path = Path("out/features.csv"), configs: Configs = STEP3) -> None:
    df = load(features_csv)
    rng = np.random.default_rng(0)
    shuffled = df.copy()
    labels = ["fwd_return_20", "excess_return_20", "beat_median", "top20_20"]
    shuffled[labels] = df.groupby("date")[labels].transform(lambda s: s.sample(frac=1, random_state=rng).to_numpy())
    scale = split(df, HOLDOUT_START, HOLDOUT_START)[0]["excess_return_20"].std()  # no label that reads the hold-out
    planted = df.assign(rsi14=df["excess_return_20"] + rng.normal(0, scale, len(df)))
    rows = evaluate(walk_forward(df, BASELINES["equal_weight"]))["universe"]["rows"]
    for name, (model, inputs) in configs.items():
        noise = evaluate(run(shuffled, model, "beat_median", inputs)[0])["universe"]
        assert noise["rows"] == rows, (noise["rows"], rows)
        assert abs(noise["auc_beat_median"] - 0.5) < 0.02, (name, noise["auc_beat_median"])
        signal = evaluate(run(planted, model, "beat_median", inputs)[0])["universe"]["auc_beat_median"]
        assert signal > 0.7, (name, signal)
        log.info(f"{name}: shuffled AUC {noise['auc_beat_median']:.3f}, planted AUC {signal:.3f}")


if __name__ == "__main__":
    extra = "--extra" in sys.argv
    paths = [Path(arg) for arg in sys.argv[1:] if not arg.startswith("--")]
    step = ("features_step4.csv", "models_step4.md") if extra else ("features.csv", "models.md")
    paths += [Path("out") / name for name in step[len(paths) :]]
    if "--check" in sys.argv:
        check(paths[0], STEP4 if extra else STEP3)
    else:
        main(paths[0], paths[1], STEP4 if extra else STEP3)
