"""The indicator library the analysis depends on, as an interface (like `PriceSource` for the price sources).

Features ask an `Indicators` for moving averages, RSI and so on; which library computes them is decided once, where the
engine is created (`scripts/vn_stock_analyze.py`). To change library, subclass `Indicators` in this package, export it
in `__init__.py`, and add it to `ENGINES` in `tests/libs/indicators/test_contract.py`.

Every method takes and returns plain lists of floats, one output per input row, the start padded with `None` until the
window is full. Whether a value is *trusted* (warm-up) is decided by the minimum rows of the scoring table, not here.
"""

from abc import ABC, abstractmethod

Values = list[float]
Series = list[float | None]
Flags = dict[str, list[bool]]


class Indicators(ABC):
    @abstractmethod
    def sma(self, values: Values, window: int) -> Series:
        """Simple moving average."""

    @abstractmethod
    def rsi(self, values: Values, window: int = 14) -> Series:
        """Wilder RSI, 0..100, seeded with the average of the first `window` changes."""

    @abstractmethod
    def stddev(self, values: Values, window: int) -> Series:
        """Population standard deviation (ddof 0) of each window."""

    @abstractmethod
    def ppo_histogram(self, values: Values, fast: int = 12, slow: int = 26, signal: int = 9) -> Series:
        """MACD normalised by price, as a fraction (0.005 = 0.5%).

        `ppo = (EMA fast - EMA slow) / EMA slow`, histogram = `ppo - EMA(ppo, signal)`.
        """

    @abstractmethod
    def macd(self, values: Values, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
        """The MACD line (EMA fast - EMA slow, in the unit of `values`), its signal (EMA of the line) and the histogram
        (line - signal). Absolute, unlike `ppo_histogram`: compare its sign, or divide it by the price."""

    @abstractmethod
    def bullish_patterns(self, opens: Values, highs: Values, lows: Values, closes: Values) -> Flags:
        """Keys engulfing, hammer, morning_star, piercing: one flag per row, true where the bullish pattern completes.

        The engine's own pattern definitions apply (a library may require a gap for the morning star and the piercing
        line, which HOSE's opening auction almost never produces).
        """

    @abstractmethod
    def bearish_patterns(self, opens: Values, highs: Values, lows: Values, closes: Values) -> Flags:
        """Keys engulfing, evening_star, evening_doji_star, dark_cloud, three_black_crows, shooting_star: one flag per
        row, true where the bearish pattern completes (Phase 7's exit signal F). The engine's own definitions apply,
        and they read no trend: whether the candle stands at a top is the caller's test.
        """
