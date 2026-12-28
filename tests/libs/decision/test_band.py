import datetime as dt

import pytest
from sqlalchemy import Engine

from libs.db.models import Price
from libs.decision import band, panel
from libs.decision.outcome import HORIZON, fill_outcomes, outcome
from scripts.vn_stock_decision_report import _CHANGES
from tests.libs.decision.test_outcome import bars, decide, hits

LAST_HNX, FIRST_HOSE = dt.date(2026, 12, 23), dt.date(2026, 12, 28)
# 21 weekdays from 2026-12-14, so both days are inside the window of a decision on the first
S = [day for day in (dt.date(2026, 12, 14) + dt.timedelta(days=n) for n in range(40)) if day.weekday() < 5][
    : HORIZON + 1
]
CASES = [  # PVS came from HNX, HPG was always on HOSE
    ("PVS", LAST_HNX, 0.099, True),
    ("PVS", LAST_HNX, -0.099, True),
    ("PVS", LAST_HNX, 0.12, False),  # beyond HNX's band too
    ("PVS", FIRST_HOSE, 0.099, False),  # the first session under HOSE's band
    ("PVS", FIRST_HOSE, 0.069, True),
    ("HPG", LAST_HNX, 0.099, False),
    ("HPG", LAST_HNX, 0.069, True),
]


def weekday(day: dt.date) -> bool:
    return day.weekday() < 5


def jump(day: dt.date, move: float, sessions: list[dt.date] = S) -> dict[dt.date, float]:
    """Flat closes but for one move, on `day`."""
    return {session: 20.0 if session < day else 20.0 * (1 + move) for session in sessions}


def price(symbol: str, day: dt.date, close: float) -> Price:
    row = dict(symbol=symbol, date=day, source="test", open=close, high=close, low=close, close=close, volume=1_000)
    return Price.model_validate(row)


def test_the_hnx_stocks_are_the_299_that_moved() -> None:
    assert len(band.hnx_symbols()) == 299
    assert {"PVS", "SHS", "IDC", "MBS"} <= band.hnx_symbols()
    assert not {"HPG", "FPT", "GDA", "AMY"} & band.hnx_symbols()  # GDA, AMY: added to the CSV with them, not from HNX


@pytest.mark.parametrize(("symbol", "day", "move", "real"), CASES)
def test_the_labels_use_the_band_of_the_day_in_sql_and_in_python(
    engine: Engine, symbol: str, day: dt.date, move: float, real: bool
) -> None:
    closes = jump(day, move)
    bars(engine, symbol, closes)
    decide(engine, symbol, S[0])
    with engine.begin() as connection:
        fill_outcomes(connection, weekday)
    known = outcome(S, 0, {session: price(symbol, session, close) for session, close in closes.items()}, weekday)
    assert (hits(engine)[symbol] is not None) == (known is not None) == real


@pytest.mark.parametrize(("symbol", "day", "move", "real"), CASES)
def test_the_index_uses_the_band_of_the_day(engine: Engine, symbol: str, day: dt.date, move: float, real: bool) -> None:
    bars(engine, symbol, jump(day, move))
    with engine.connect() as connection:
        changes = dict(connection.execute(_CHANGES, band.sql_params()).all())
    assert changes[day] == (pytest.approx(move) if real else 0)
    assert sum(change != 0 for change in changes.values()) == real


def inputs(symbol: str, day: dt.date, move: float) -> dict[str, float | None]:
    """The inputs on `day`, the day of the move, after 25 flat days."""
    days = [day - dt.timedelta(days=n) for n in range(25, -1, -1)]
    return panel.extra_inputs([price(symbol, at, close) for at, close in jump(day, move, days).items()])


@pytest.mark.parametrize(("symbol", "day", "move", "real"), CASES)
def test_the_inputs_use_the_band_of_the_day(symbol: str, day: dt.date, move: float, real: bool) -> None:
    row = inputs(symbol, day, move)
    assert (row["return_1"] is not None) == real
    assert row["max_return_20"] == pytest.approx(max(move, 0.0) if real else 0.0)


def test_the_ceiling_days_use_the_band_of_the_day() -> None:
    seven = inputs("PVS", LAST_HNX, 0.07)  # no limit on HNX, the ceiling on HOSE
    assert seven["limit_up_days"] == 0 and seven["dist_to_ceiling"] == pytest.approx(1.10 / 1.07 - 1)
    assert inputs("PVS", LAST_HNX, 0.099)["limit_up_days"] == 1
    assert inputs("PVS", LAST_HNX, -0.099)["limit_down_days"] == 1
    hose = inputs("PVS", FIRST_HOSE, 0.069)
    assert hose["limit_up_days"] == 1 and hose["dist_to_ceiling"] == pytest.approx(1.07 / 1.069 - 1)
