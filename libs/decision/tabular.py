"""The tabular deciders of Phase 2 step 5b (experiments, user 2026-11-29): logistic regression, LightGBM and TabICL on
the panel's 44 inputs (the 21 of `panel.INPUTS` and the 14 of `EXTRA` since the scoring table of 2026-12-03, the 35 of
Phase 3 before; since Phase 6 step 3, the 9 of `panel.SETUP`), label `top20_20`. Every
configuration is fixed in docs/plans/phase-2-llm-decision.md, step 5b, and named by `model_name`.

Each run rebuilds the panel from the stored prices **up to the session only**, so a late run never sees a bar after
`t`: the training rows are the panel rows whose label is known from those bars (their twentieth session is on or before
`t`), and the query rows are the candidates' rows of `t`. A model is fitted on every run; nothing is stored but the
answers. The fit-and-predict functions take plain rows (no pandas), and `research/` imports them for the later
backtest. scikit-learn, LightGBM, TabICL and torch are imported inside them: CI's test job installs only `dev`.
"""

import datetime as dt
import warnings
from collections.abc import Callable

import numpy as np
from sqlalchemy import Engine

from libs.decision import panel
from libs.decision.base import BaseDecider, Decision, verdict
from libs.decision.candidates import Candidate
from libs.decision.models import Decider
from libs.decision.outcome import HORIZON
from libs.indicators import TalibIndicators
from libs.logger import Logger, LogxideLogger

LABEL = "top20_20"
FEATURES = [*panel.INPUTS.values(), *panel.EXTRA, *panel.SETUP]  # the 44 inputs (another 44 until 2026-12-03)
C_GRID = (0.001, 0.01, 0.1, 1.0, 10.0)  # Phase 3's grid and inner folds
INNER_MONTHS = 3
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
    "num_threads": 2,  # Phase 3 used 4: threads change nothing in a deterministic LightGBM but the time
    "verbosity": -1,
}
MAX_ROUNDS, PATIENCE = 500, 50
CONTEXT_SESSIONS = 90  # TabICL: the last sessions of the training rows
# TabICL's checkpoint, pinned to the Hugging Face commit tested on 2026-11-29 (a new one is a new `model_name`)
TABICL_REPO, TABICL_FILE = "jingang/TabICL", "tabicl-classifier-v2-20260212.ckpt"
TABICL_REVISION = "4dcd344ece2c00be9e831fdd35bed57b5ad83e19"
THREADS = 2

Rows = list[dict]
# (train, query, universe) -> P(buy) of each query row; universe: every row of the training sessions and of `t`
FitPredict = Callable[[Rows, Rows, Rows], list[float]]
logger = LogxideLogger("tabular_decider")


def matrix(rows: Rows) -> np.ndarray:
    return np.array([[np.nan if row[name] is None else row[name] for name in FEATURES] for row in rows], dtype=float)


def labels(rows: Rows) -> np.ndarray:
    return np.array([row[LABEL] for row in rows], dtype=int)


def zscore(rows: Rows) -> dict[int, np.ndarray]:
    """Each input standardised with the mean and standard deviation of its session over `rows` (every row of that
    session), as `research/walk_forward.zscore` does; missing, or a constant input, becomes 0. Keyed by `id(row)`."""
    by_date: dict[dt.date, list[int]] = {}
    for index, row in enumerate(rows):
        by_date.setdefault(row["date"], []).append(index)
    x = matrix(rows)
    z = np.zeros_like(x)
    with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # an input missing on every row of a session
        for indexes in by_date.values():
            values = x[indexes]
            z[indexes] = (values - np.nanmean(values, axis=0)) / np.nanstd(values, axis=0, ddof=1)
    z = np.nan_to_num(z, nan=0.0, posinf=0.0, neginf=0.0)
    return {id(row): z[index] for index, row in enumerate(rows)}


def inner_folds(train: Rows) -> list[tuple[Rows, Rows]]:
    """Phase 3's inner walk-forward: each of the last INNER_MONTHS calendar months of the training rows is a test
    month, trained on the rows HORIZON sessions before it (`walk_forward.split`)."""
    dates = sorted({row["date"] for row in train})
    months = sorted({(day.year, day.month) for day in dates})[-INNER_MONTHS:]
    folds = []
    for year, month in months:
        before = [day for day in dates if (day.year, day.month) < (year, month)]
        if len(before) <= HORIZON:
            continue
        cut = before[-HORIZON]
        folds.append(
            (
                [row for row in train if row["date"] < cut],
                [row for row in train if (row["date"].year, row["date"].month) == (year, month)],
            )
        )
    return folds


def needed(folds: list[tuple[Rows, Rows]]) -> list[tuple[Rows, Rows]]:
    """C and the rounds come from the inner folds: without one there is nothing to choose them from. The earliest
    session that can be decided has training rows in at least two calendar months (the live panel starts in 2025,
    so only a backtest started near the panel's start meets this)."""
    if not folds:
        raise RuntimeError("no inner fold: the training rows span fewer than two calendar months")
    return folds


def logistic(train: Rows, query: Rows, universe: Rows) -> list[float]:
    """L2 logistic regression on the per-session z-scores, C from C_GRID by the inner folds' log loss."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import log_loss

    z = zscore(universe)  # every row of each session, labelled or not, as Phase 3 standardised

    def x(rows: Rows) -> np.ndarray:
        return np.array([z[id(row)] for row in rows])

    def fit(c: float, rows: Rows) -> LogisticRegression:
        return LogisticRegression(C=c, max_iter=1000).fit(x(rows), labels(rows))

    folds = needed(inner_folds(train))
    loss = {
        c: np.mean([log_loss(labels(te), fit(c, tr).predict_proba(x(te))[:, 1], labels=[0, 1]) for tr, te in folds])
        for c in C_GRID
    }
    return fit(min(loss, key=loss.get), train).predict_proba(x(query))[:, 1].tolist()


def lightgbm(train: Rows, query: Rows, _universe: Rows) -> list[float]:
    """LightGBM on the raw inputs, rounds from the inner folds' early stopping, probability through the isotonic map
    of the inner folds' predictions."""
    import lightgbm as lgb
    from sklearn.isotonic import IsotonicRegression

    rounds, predicted, actual = [], [], []
    for fold, test in needed(inner_folds(train)):
        fitted = lgb.Dataset(matrix(fold), labels(fold))
        booster = lgb.train(
            LGB_PARAMS,
            fitted,
            MAX_ROUNDS,
            valid_sets=[lgb.Dataset(matrix(test), labels(test), reference=fitted)],
            callbacks=[lgb.early_stopping(PATIENCE, verbose=False)],
        )
        rounds.append(booster.best_iteration)
        predicted.append(booster.predict(matrix(test), num_iteration=booster.best_iteration))
        actual.append(labels(test))
    booster = lgb.train(LGB_PARAMS, lgb.Dataset(matrix(train), labels(train)), max(1, round(float(np.mean(rounds)))))
    iso = IsotonicRegression(y_min=0, y_max=1, out_of_bounds="clip").fit(
        np.concatenate(predicted), np.concatenate(actual)
    )
    return iso.predict(booster.predict(matrix(query))).tolist()


def tabicl(train: Rows, query: Rows, _universe: Rows) -> list[float]:  # pragma: no cover (torch: the live test)
    """TabICL with the last CONTEXT_SESSIONS sessions of the training rows as its context (step 5's configuration)."""
    import torch
    from huggingface_hub import hf_hub_download
    from tabicl import TabICLClassifier

    torch.set_num_threads(THREADS)
    sessions = sorted({row["date"] for row in train})[-CONTEXT_SESSIONS:]
    context = [row for row in train if row["date"] >= sessions[0]]
    model = TabICLClassifier(
        device="cpu",
        kv_cache=True,
        n_jobs=THREADS,
        model_path=hf_hub_download(TABICL_REPO, TABICL_FILE, revision=TABICL_REVISION),
    ).fit(matrix(context), labels(context))
    return model.predict_proba(matrix(query))[:, 1].tolist()


def panel_rows(engine: Engine, session: dt.date, is_working_day: Callable[[dt.date], bool]) -> Rows:
    """The panel over the stored prices up to `session` (never after), from the WARM_UP-th session since the backfill,
    as `research/export_features` starts it."""
    prices = {
        symbol: [row for row in rows if row.date <= session] for symbol, rows in panel.load_prices(engine).items()
    }
    sessions = sorted({row.date for rows in prices.values() for row in rows if row.date >= panel.BACKFILL_START})
    if not sessions:
        return []
    start = sessions[min(panel.WARM_UP, len(sessions)) - 1]
    return panel.build_panel(prices, start, session, is_working_day, TalibIndicators())


class TabularDecider(BaseDecider):
    kind = Decider.TABULAR

    def __init__(
        self, model_name: str, fit_predict: FitPredict, rows: Callable[[dt.date], Rows], log: Logger = logger
    ) -> None:
        """`rows(session)`: the panel up to the session (`panel_rows` in the scripts, a list in the tests)."""
        self.model_name = model_name
        self.fit_predict = fit_predict
        self.rows = rows
        self.log = log

    def decide_all(self, session: dt.date, candidates: list[Candidate]) -> dict[str, Decision]:
        """Training rows end HORIZON sessions before `session` (`walk_forward.split`'s gap), whatever `rows` holds, so
        no training label needs a bar after `session`. A candidate missing from the panel's rows of `session` (the
        replayed screen did not keep it) is left out and counted in the log."""
        rows = self.rows(session)
        before = sorted({row["date"] for row in rows if row["date"] < session})
        cut = before[-HORIZON] if len(before) >= HORIZON else dt.date.min
        kept = [row for row in rows if row["date"] < cut]
        train = [row for row in kept if row[LABEL] is not None]
        today = [row for row in rows if row["date"] == session]
        wanted = {candidate.symbol for candidate in candidates}
        query = [row for row in today if row["symbol"] in wanted]
        self.log.info(
            "%s: %d training rows to %s, %d of %d candidates in the panel of %s",
            self.model_name,
            len(train),
            max((row["date"] for row in train), default="none"),
            len(query),
            len(candidates),
            session,
        )
        if candidates and (not query or not train):  # a green job that stores nothing would hide it
            raise RuntimeError(f"{self.model_name}: {len(query)} candidates in the panel, {len(train)} training rows")
        if not query:
            return {}
        probabilities = self.fit_predict(train, query, kept + today)
        window = {"train_rows": len(train), "train_from": str(train[0]["date"]), "train_to": str(train[-1]["date"])}
        return {
            row["symbol"]: Decision(
                decision=verdict(probability),
                probability=probability,
                input={**window, "row": {name: row[name] for name in FEATURES}},
            )
            for row, probability in zip(query, probabilities, strict=True)
        }


# Still `-44` after the scoring table of 2026-12-03 changed the inputs (user, 2026-12-03): a decision stored before
# 2026-12-04 under these names used the old 44 (Phase 6, step 1 notes)
MODELS: dict[str, tuple[str, FitPredict]] = {
    "logistic": ("sklearn/logistic-top20_20-44", logistic),
    "lightgbm": ("lightgbm/top20_20-44", lightgbm),
    "tabicl": ("tabicl/v2-90-sessions-top20_20-44", tabicl),
}
