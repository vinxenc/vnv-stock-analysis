"""The forecast deciders of Phase 2 step 5b (experiments, user 2026-11-29): Chronos-2, TiRex-2 and Kronos-base forecast
each candidate's next 20 closes from its bars up to the session, and the probability of buy is the forecast's
probability that the twentieth close is at least 10% above the session's close (`hit10_20`, Phase 6 step 3: they
forecast one symbol's path, so they cannot see the session's percentile of `top20_20`). The configurations are fixed in
docs/plans/phase-2-llm-decision.md, step 5b, and named by `model_name`.

The bars are those of the run's history (`out/vn_stock_history/<SYMBOL>.json`, what `vn_stock_get_history` wrote),
cut at the session, the last `BARS`. torch and the model libraries are imported inside the forecast functions: CI's
test job installs only `dev`, and the tests pass fakes.
"""

import datetime as dt
from collections.abc import Callable
from pathlib import Path

import numpy as np

from libs.decision.base import BaseDecider, Decision, verdict
from libs.decision.candidates import Bar, Candidate, read_bars
from libs.decision.models import Decider
from libs.decision.outcome import HORIZON, TARGET_FORECAST
from libs.logger import Logger, LogxideLogger

TARGET = float(TARGET_FORECAST)  # P(close(t + HORIZON) >= close(t) * (1 + TARGET)): `hit10_20`
BARS = 260  # the last 260 bars of the history (`HISTORY_SESSIONS`, 360 since 2026-12-03): Kronos's max context is 512
THREADS = 2
KRONOS_PATHS = 20  # sampled paths: P moves in steps of 1 / 20
CHRONOS_LEVELS = (0.01, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85)
CHRONOS_LEVELS += (0.9, 0.95, 0.99)  # every level Chronos-2 was trained on

# The Hugging Face commits the weights are loaded from, the ones tested on 2026-11-29: a publisher's later upload never
# answers under the same `model_name`. A new revision is a new configuration, so a new `model_name` (plan, step 5b).
REVISIONS = {
    "amazon/chronos-2": "29ec3766d36d6f73f0696f85560a422f50e8498c",
    "NX-AI/TiRex-2": "352636173653592b6dceb3fbeee9224ca97952a9",
    "NeoQuasar/Kronos-Tokenizer-base": "0e0117387f39004a9016484a186a908917e22426",
    "NeoQuasar/Kronos-base": "2b554741eca47781b64468546e77fef3e85130e6",
}

Series = list[list[Bar]]
# bars of each candidate -> its P(close(t+20) >= close(t) * (1 + TARGET)) and the step-20 forecast it came from, stored
# in `input` so the forecast itself can be scored later (MAE against the random walk, Phase 4)
Forecast = Callable[[Series], list[tuple[float, dict]]]
logger = LogxideLogger("forecast_decider")


def above(levels: list[float] | tuple[float, ...], values: np.ndarray, threshold: float) -> float:
    """P(value >= threshold) from the quantiles `values` at `levels`: 1 minus the level where the threshold falls,
    interpolated, clipped to the outermost levels (beyond them the model says nothing more)."""
    return float(1 - np.interp(threshold, np.sort(values), levels))


def from_quantiles(levels: list[float] | tuple[float, ...], values: np.ndarray, bars: list[Bar]) -> tuple[float, dict]:
    """The probability of buy and the step-20 quantiles it was read from (level -> close)."""
    values = np.sort(np.asarray(values, dtype=float))
    quantiles = {f"{level:g}": round(float(value), 6) for level, value in zip(levels, values, strict=True)}
    return above(levels, values, threshold(bars)), {"quantiles_20": quantiles}


def threshold(bars: list[Bar]) -> float:
    return bars[-1].close * (1 + TARGET)


def _torch() -> None:
    import torch

    torch.set_num_threads(THREADS)
    torch.manual_seed(0)  # Kronos samples; the others are deterministic


def chronos(series: Series) -> list[tuple[float, dict]]:  # pragma: no cover (torch: the live test)
    import pandas as pd
    from chronos import Chronos2Pipeline

    _torch()
    pipeline = Chronos2Pipeline.from_pretrained(
        "amazon/chronos-2", device_map="cpu", revision=REVISIONS["amazon/chronos-2"]
    )
    frame = pd.DataFrame(
        [{"id": i, "timestamp": bar.date, "target": bar.close} for i, bars in enumerate(series) for bar in bars]
    )
    # the bars are sessions, not calendar days: one step per row, the dates only order them
    frame["timestamp"] = pd.Timestamp("2000-01-03") + pd.to_timedelta(frame.groupby("id").cumcount(), unit="D")
    out = pipeline.predict_df(
        frame,
        prediction_length=HORIZON,
        quantile_levels=list(CHRONOS_LEVELS),
        id_column="id",
        timestamp_column="timestamp",
        target="target",
    )
    last = out.groupby("id").tail(1).set_index("id")
    columns = [str(level) for level in CHRONOS_LEVELS]
    return [from_quantiles(CHRONOS_LEVELS, last.loc[i, columns].to_numpy(float), bars) for i, bars in enumerate(series)]


def tirex(series: Series) -> list[tuple[float, dict]]:  # pragma: no cover (torch: the live test)
    import torch
    from tirex2 import TimeseriesType, load_model

    _torch()
    model = load_model("NX-AI/TiRex-2", device="cpu", hf_kwargs={"revision": REVISIONS["NX-AI/TiRex-2"]})
    levels = [float(level) for level in model.quantiles]  # 0.1 to 0.9
    inputs = [
        TimeseriesType(
            target=torch.tensor([[bar.close for bar in bars]], dtype=torch.float32),
            past_covariates=None,
            future_covariates=None,
        )
        for bars in series
    ]
    out = model.forecast(inputs, prediction_length=HORIZON, output_type="numpy")
    return [from_quantiles(levels, np.asarray(f)[0, :, -1], bars) for f, bars in zip(out, series, strict=True)]


def kronos(series: Series) -> list[tuple[float, dict]]:  # pragma: no cover (torch: the live test)
    """The share of KRONOS_PATHS sampled paths whose twentieth close reaches the threshold. Kronos averages the samples
    of one call, so each path is its own call with `sample_count=1`."""
    import pandas as pd

    from libs.vendor.kronos import Kronos, KronosPredictor, KronosTokenizer

    _torch()
    tokenizer = KronosTokenizer.from_pretrained(
        "NeoQuasar/Kronos-Tokenizer-base", revision=REVISIONS["NeoQuasar/Kronos-Tokenizer-base"]
    )
    predictor = KronosPredictor(
        Kronos.from_pretrained("NeoQuasar/Kronos-base", revision=REVISIONS["NeoQuasar/Kronos-base"]),
        tokenizer,
        device="cpu",
        max_context=512,
    )
    frames, past, future = [], [], []
    for bars in series:
        frame = pd.DataFrame([bar.model_dump() for bar in bars])
        frames.append(
            frame.assign(amount=frame["close"] * frame["volume"])[["open", "high", "low", "close", "volume", "amount"]]
        )
        dates = pd.Series(pd.to_datetime(frame["date"]))
        past.append(dates)
        future.append(pd.Series(pd.bdate_range(dates.iloc[-1] + pd.offsets.BDay(), periods=HORIZON)))
    closes: list[list[float]] = [[] for _ in series]  # each path's last close
    by_length: dict[int, list[int]] = {}  # `predict_batch` needs one history length per batch
    for index, bars in enumerate(series):
        by_length.setdefault(len(bars), []).append(index)
    for _ in range(KRONOS_PATHS):
        for indexes in by_length.values():
            pick = [frames[i] for i in indexes], [past[i] for i in indexes], [future[i] for i in indexes]
            paths = predictor.predict_batch(*pick, pred_len=HORIZON, T=1.0, top_p=0.9, sample_count=1, verbose=False)
            for i, path in zip(indexes, paths, strict=True):
                closes[i].append(float(path["close"].iloc[-1]))
    return [
        # compared unrounded: only the stored copy is rounded
        (float(np.mean(np.array(paths) >= threshold(bars))), {"paths_20": [round(close, 6) for close in paths]})
        for paths, bars in zip(closes, series, strict=True)
    ]


class ForecastDecider(BaseDecider):
    kind = Decider.FORECAST

    def __init__(self, model_name: str, forecast: Forecast, history_dir: Path, log: Logger = logger) -> None:
        self.model_name = model_name
        self.forecast = forecast
        self.history_dir = history_dir
        self.log = log

    def decide_all(self, session: dt.date, candidates: list[Candidate]) -> dict[str, Decision]:
        """A candidate whose last bar is not the session's (it cannot be: the screen kept it for a bar on `t`) fails
        the run."""
        series = []
        for candidate in candidates:
            bars = [bar for bar in read_bars(self.history_dir / f"{candidate.symbol}.json") if bar.date <= session]
            if not bars or bars[-1].date != session:
                raise RuntimeError(f"{self.model_name}: {candidate.symbol} has no bar on {session}")
            series.append(bars[-BARS:])
        answers = self.forecast(series) if series else []
        self.log.info("%s: %d candidates forecast for %s", self.model_name, len(series), session)
        return {
            candidate.symbol: Decision(
                decision=verdict(probability),
                probability=probability,
                input={"bars": len(bars), "first_bar": str(bars[0].date), "close": bars[-1].close, **forecast},
            )
            for candidate, bars, (probability, forecast) in zip(candidates, series, answers, strict=True)
        }


# The `model_name`s of the 20-session question (Phase 6 step 3): the rows carry no prompt version, so the name tells
# them from the 5-session rows stored under the bare model ids.
MODELS: dict[str, tuple[str, Forecast]] = {
    "chronos": ("amazon/chronos-2-hit10_20", chronos),
    "tirex": ("NX-AI/TiRex-2-hit10_20", tirex),
    "kronos": ("NeoQuasar/Kronos-base-hit10_20", kronos),
}
