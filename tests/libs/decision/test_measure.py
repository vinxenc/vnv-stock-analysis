import datetime as dt

import pytest

from libs.decision.measure import (
    REGIME_SESSIONS,
    Answer,
    Forecast,
    Item,
    Setup,
    asks_top20_20,
    calibration,
    daily_cross_weekly_up,
    forecast_stat,
    regimes,
    report,
    stat,
)
from libs.decision.outcome import HORIZON

DAY = dt.date(2026, 12, 3)


@pytest.mark.parametrize(
    ("decider", "model_name", "version", "asked"),
    [
        ("llm", "anthropic/claude", 4, True),
        ("llm", "anthropic/claude", 3, False),
        ("llm", "anthropic/claude", None, False),
        ("decision_model", "jev", 2, True),
        ("decision_model", "jev", 1, False),
        ("tabular", "lightgbm/top20_20-44", None, True),
        ("tabular", "lightgbm/hit_3pct_5-35", None, False),
        ("forecast", "amazon/chronos-2-hit10_20", None, True),
        ("forecast", "amazon/chronos-2", None, False),
        ("other", "x", 9, False),
    ],
)
def test_only_the_answers_to_the_20_session_question(decider: str, model_name: str, version: int, asked: bool) -> None:
    assert asks_top20_20(decider, model_name, version) is asked


def test_the_excess_is_averaged_over_the_periods_and_its_t_needs_two_with_a_spread() -> None:
    assert stat([]) == (0, 0, None, None, None, None)
    one = stat([Item(0, True, 0.2, True), Item(0, True, 0.2, False)])
    assert one == (2, 1, 0.5, pytest.approx(0.2), pytest.approx(0.3), None)
    flat = stat([Item(0, None, 0.2, True), Item(1, None, 0.2, True)])
    assert flat.t is None  # no spread
    # period 0: 1/1 - 0.2 = 0.8; period 1: 1/2 - 0.2 = 0.3; mean 0.55, sd 0.354, t = 0.55 / (0.354 / sqrt 2) = 2.2
    two = stat([Item(0, None, 0.2, True), Item(1, None, 0.2, True), Item(1, None, 0.2, False)])
    assert (two.periods, two.excess, two.t) == (2, pytest.approx(0.55), pytest.approx(2.2))


def test_regime_is_up_when_the_index_is_above_its_average() -> None:
    days = [DAY + dt.timedelta(days=n) for n in range(REGIME_SESSIONS + 1)]
    up = regimes([(day, 0.01) for day in days])
    assert up[days[REGIME_SESSIONS - 2]] is None  # not enough sessions yet
    assert up[days[REGIME_SESSIONS - 1]] is True and up[days[-1]] is True
    down = regimes([(day, -0.01) for day in days])
    assert down[days[-1]] is False
    assert regimes([]) == {}


def test_calibration_bins_and_brier() -> None:
    brier, bins = calibration([0.05, 0.35, 0.38, 1.0], [False, True, False, True])
    assert brier == pytest.approx((0.05**2 + 0.65**2 + 0.38**2 + 0) / 4)
    assert bins == [(0, 1, 0.05, 0.0), (3, 2, pytest.approx(0.365), 0.5), (9, 1, 1.0, 1.0)]  # 1.0 is in the last bin


def test_h3_is_the_daily_cross_with_the_weekly_histogram_above_0() -> None:
    setup = {"sessions_since_macd_cross": 2, "macd_minus_signal": 0.01, "w_macd_hist": 0.02}
    assert daily_cross_weekly_up(setup)
    assert not daily_cross_weekly_up({**setup, "sessions_since_macd_cross": 3})
    assert not daily_cross_weekly_up({**setup, "w_macd_hist": 0.0})
    assert not daily_cross_weekly_up({**setup, "macd_minus_signal": None})
    assert not daily_cross_weekly_up({})


def test_no_outcome_yet() -> None:
    assert "No answer to the 20-session question has an outcome yet." in report([], {}, {}, [], {}, DAY)


def answer(
    symbol: str, key: str, probability: float, hit: bool, *, session: dt.date = DAY, **kwargs: float | None
) -> Answer:
    forecast, hit10_20 = bool(kwargs.get("forecast")), bool(kwargs.get("hit10_20"))
    moves = kwargs.get("return_20") or 0.0, kwargs.get("move_20") or 0.0, kwargs.get("median")
    return Answer(session, symbol, key, forecast, probability, probability >= 0.35, hit, hit10_20, *moves)


def test_the_rank_ic_is_averaged_per_period_and_the_mae_set_beside_the_random_walk() -> None:
    days = [DAY + dt.timedelta(days=n) for n in range(8)]
    position = dict(zip(days, [0, HORIZON, 2 * HORIZON, 2, 3, 1, HORIZON + 1, 2 * HORIZON + 1], strict=True))

    def row(n: int, probability: float, return_20: float, **kwargs: float | None) -> Answer:
        return answer(f"S{probability}", "fc", probability, False, session=days[n], return_20=return_20, **kwargs)

    rows = [row(0, 0.1, 0.01), row(0, 0.2, 0.02), row(0, 0.3, 0.03)]  # IC 1
    rows += [row(1, 0.1, 0.03), row(1, 0.2, 0.01), row(1, 0.3, 0.02)]  # ranks 1 2 3 against 3 1 2: IC -0.5
    rows += [row(2, 0.1, 0.01, median=0.05, move_20=0.10), row(2, 0.2, 0.02, median=-0.02, move_20=0.0)]  # IC 1
    rows += [row(3, 0.5, 0.01, hit10_20=True)]  # one row: no IC
    rows += [row(4, 0.4, 0.01), row(4, 0.4, 0.02)]  # one probability: no IC
    rows += [row(5, 0.1, 0.03), row(5, 0.2, 0.01), row(5, 0.3, 0.02)]  # IC -0.5
    rows += [row(6, 0.1, 0.01), row(6, 0.2, 0.02)]  # IC 1
    rows += [row(7, 0.1, 0.03), row(7, 0.2, 0.01), row(7, 0.3, 0.02)]  # IC -0.5
    # Offset 0 (positions 0, 20, 40): ICs 1, -0.5, 1, sd 0.866, t = 0.5 / (0.866 / sqrt 3) = 1. Offset 1 (positions 1,
    # 21, 41): -0.5, 1, -0.5, t = 0. The t is their mean, 0.5. Every period has 1 and -0.5, mean 0.25: a t over the
    # periods would have no spread, so none.
    assert forecast_stat(rows, position) == Forecast(
        rows=19,
        sessions=6,
        periods=3,
        ic=pytest.approx(0.25),
        t=pytest.approx(0.5),
        buys=pytest.approx(1 / 3),  # 3 buys (p >= 0.35), one hit10_20
        every=pytest.approx(1 / 19),
        mae=pytest.approx((0.05 + 0.02) / 2),
        walk=pytest.approx(0.10 / 2),
    )
    assert forecast_stat([], {}) == Forecast(0, 0, 0, None, None, None, None, None, None)


def test_report() -> None:
    later = DAY + dt.timedelta(days=HORIZON)  # the next period
    sessions = [DAY + dt.timedelta(days=n) for n in range(HORIZON * 3)]  # both periods complete
    universe = {(t, s): (s in ("A", "F"), s == "A") for t in (DAY, later) for s in "ABCDEFGHIJ"}  # base rate 20%
    answers = [
        answer("A", "x/llm v4", 0.6, True),
        answer("B", "x/llm v4", 0.2, False),
        answer("A", "y/fc-hit10_20", 0.5, True, forecast=True, hit10_20=True),
        answer("C", "x/llm v4", 0.4, False, session=later),
    ]
    setups = {
        (DAY, "A"): Setup(70.0, True, {}),
        (DAY, "B"): Setup(45.0, False, {"sessions_since_macd_cross": 0, "macd_minus_signal": 0.1, "w_macd_hist": 1}),
        (later, "C"): Setup(None, None, {}),
    }
    text = report(answers, universe, setups, sessions, {DAY: True, later: False}, DAY)
    lines = text.splitlines()
    assert "3 candidate rows with an outcome, 2 sessions." in lines[2]
    assert "| every candidate (H1) | 3 | 2 | 33.3% | 20.0% | +5.0% | 0.20 | +30.0% (2) | -20.0% (1) |" in lines
    assert "| top 5 by score | 2 | 1 | 50.0% | 20.0% | +30.0% | — | +30.0% (2) | — (0) |" in lines
    assert "| entry_setup (H2) | 1 | 1 | 100.0% | 20.0% | +80.0% | — | +80.0% (1) | — (0) |" in lines
    assert "| no entry_setup | 1 | 1 | 0.0% | 20.0% | -20.0% | — | -20.0% (1) | — (0) |" in lines
    assert (
        "| daily cross, weekly histogram > 0 (H3) | 1 | 1 | 0.0% | 20.0% | -20.0% | — | -20.0% (1) | — (0) |" in lines
    )
    assert "| buy: x/llm v4 (H4) | 2 | 2 | 50.0% | 20.0% | +30.0% | 0.60 | +80.0% (1) | -20.0% (1) |" in lines
    assert "| buy: y/fc-hit10_20 (H4) | 1 | 1 | 100.0% | 20.0% | +80.0% | — | +80.0% (1) | — (0) |" in lines
    assert any(line.startswith("| x/llm v4 | top20_20 | 3 |") for line in lines)
    assert "| y/fc-hit10_20 | hit10_20 | 1 | 0.250 | 0.5: 1, 0.50, 100.0% |" in lines  # scored on its own event
    assert "| y/fc-hit10_20 | 1 | 0 | 0 | — | — | 100.0% | 100.0% | — | — | — |" in lines  # one row, no median


def test_the_top_5_breaks_a_tie_by_symbol_never_by_the_outcome() -> None:
    sessions = [DAY + dt.timedelta(days=n) for n in range(HORIZON * 2)]
    universe = {(DAY, s): (s == "F", False) for s in "ABCDEF"}
    answers = [answer(s, "x/llm v4", 0.1, s == "F") for s in "ABCDEF"]
    setups = {(DAY, s): Setup(50.0, None, {}) for s in "ABCDEF"}  # one score: A to E, F (the hit) is sixth
    lines = report(answers, universe, setups, sessions, {}, DAY).splitlines()
    assert any(line.startswith("| top 5 by score | 5 | 1 | 0.0% |") for line in lines)
    assert "## Forecasts on hit10_20" not in lines  # no forecast decider


def test_the_periods_start_at_the_anchor() -> None:
    sessions = [DAY + dt.timedelta(days=n) for n in range(HORIZON * 3)]
    late = sessions[HORIZON]  # the first labelled answer, one block after the anchor
    lines = report([answer("A", "x", 0.6, True, session=late)], {(late, "A"): (True, False)}, {}, sessions, {}, DAY)
    assert lines.splitlines()[2].startswith("1 candidate rows")
    early = report(
        [answer("A", "x", 0.6, True, session=late), answer("B", "x", 0.6, True, session=sessions[HORIZON - 1])],
        {(late, "A"): (True, False), (sessions[HORIZON - 1], "B"): (True, False)},
        {},
        sessions,
        {},
        DAY,
    )
    assert "| buy: x (H4) | 2 | 2 |" in early  # sessions 19 and 20 fall in blocks 0 and 1 from the anchor


def test_a_period_counts_once_complete() -> None:
    sessions = [DAY + dt.timedelta(days=n) for n in range(HORIZON * 3 - 1)]  # block 1 lacks its last t+20
    answers = [answer("A", "x", 0.6, False), answer("B", "x", 0.6, True, session=sessions[HORIZON])]
    universe = {(DAY, "A"): (False, False), (sessions[HORIZON], "B"): (True, False)}
    lines = report(answers, universe, {}, sessions, {}, DAY).splitlines()
    assert "| buy: x (H4) | 1 | 1 | 0.0% | 0.0% | +0.0% | — | — (0) | — (0) |" in lines
    assert "is complete yet" in report(answers, universe, {}, sessions[: HORIZON * 2 - 1], {}, DAY)


def test_the_deciders_are_also_compared_on_the_same_rows() -> None:
    sessions = [DAY + dt.timedelta(days=n) for n in range(HORIZON * 2)]
    universe = {(DAY, s): (s == "A", False) for s in "ABCDE"}
    # X answered only A (a hit), Y only B (a miss): a partial run, so neither row is common
    answers = [answer("A", "x", 0.6, True), answer("B", "y", 0.6, False), answer("C", "x", 0.6, False)]
    answers.append(answer("C", "y", 0.6, False))
    text = report(answers, universe, {}, sessions, {}, DAY)
    same = text.split("## On the same rows")[1].split("## Calibration")[0].splitlines()
    assert "1 candidate rows that every decider due on their session answered" in same[2]
    assert "| every candidate (H1) | 1 | 1 | 0.0% | 20.0% | -20.0% | — | — (0) | — (0) |" in same
    assert "| buy: x (H4) | 1 | 1 | 0.0% | 20.0% | -20.0% | — | — (0) | — (0) |" in same  # C only, not A
    assert "| buy: x (H4) | 2 | 1 | 50.0% | 20.0% | +30.0% | — | — (0) | — (0) |" in text  # on all its rows
