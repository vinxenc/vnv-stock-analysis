import datetime as dt
import json
import math
from collections.abc import Callable

import pytest
from sqlalchemy import Engine, text
from sqlmodel import Session

from libs.analysis import scoring
from libs.analysis.models import IndicatorStatus
from libs.analysis.report import build_report
from libs.constants import HISTORY_SESSIONS
from libs.db.models import Price
from libs.decision import panel
from libs.decision.outcome import HORIZON, fill_outcomes, outcome, rank
from libs.indicators import TalibIndicators
from scripts.vn_stock_analyze import store
from scripts.vn_stock_get_history import get_history
from scripts.vn_stock_screen import screen
from tests.libs.decision.test_outcome import LIQUID, S, walk

ENGINE = TalibIndicators()
META = json.dumps(scoring.metadata())  # today's table, as `store` writes it
FIRST = dt.date(2025, 1, 1)


def every_day(day: dt.date) -> bool:
    return True


def seed(engine: Engine, symbol: str, count: int, volume: int = 3_000_000, phase: float = 0.0) -> list[dt.date]:
    """`count` daily bars from FIRST, a wavy price around 10 (thousand VND): 3,000,000 shares make 30 billion VND."""
    rows = []
    for n in range(count):
        close = round(10 + 2 * math.sin(n / 7 + phase) + n / 100, 2)
        day = FIRST + dt.timedelta(days=n)
        high, low = close * 1.01, close * 0.99
        rows.append({"symbol": symbol, "date": day, "o": close, "h": high, "l": low, "c": close, "v": volume + n})
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO vn_stock_prices (symbol, source, unit, date, open, high, low, close, volume)"
                " VALUES (:symbol, 'test', 'thousand VND', :date, :o, :h, :l, :c, :v)"
            ),
            rows,
        )
    return [row["date"] for row in rows]


def build(
    engine: Engine, start: dt.date = FIRST, end: dt.date = dt.date(2030, 1, 1), working: Callable = every_day
) -> list[dict]:
    return panel.build_panel(panel.load_prices(engine), start, end, working, ENGINE)


def at(rows: list[dict], day: dt.date) -> dict[str, dict]:
    return {row["symbol"]: row for row in rows if row["date"] == day}


def test_the_panel_has_21_inputs() -> None:
    """The scoring table of 2026-12-03 less #5 (too many rows) and #19 (#1 again)."""
    assert len(panel.INPUTS) == 21
    assert "close_vs_sma200" not in panel.INPUTS.values()
    assert {"rsi14_week", "rsi14_month", "weekly_close_up"} <= set(panel.INPUTS.values())


def bars(closes: list[float], volumes: list[int] | None = None, opens: list[float] | None = None) -> list[Price]:
    """Daily bars from FIRST: high 2% above the higher of open and close, low 1% below the lower."""
    volumes = volumes or [1_000] * len(closes)
    opens = opens or closes
    return [
        Price.model_validate(
            {
                "symbol": "X",
                "date": FIRST + dt.timedelta(days=n),
                "source": "test",
                "open": o,
                "high": max(o, c) * 1.02,
                "low": min(o, c) * 0.99,
                "close": c,
                "volume": v,
            }
        )
        for n, (o, c, v) in enumerate(zip(opens, closes, volumes, strict=True))
    ]


def test_the_extra_inputs_on_hand_made_bars() -> None:
    # 60 bars: flat at 10, then +6.9% (a ceiling close after tick rounding), +6.4% (not one), -6.6% (a floor close)
    closes = [10.0] * 56 + [10.69, 11.37416, 10.623465, 10.5]
    volumes = [1_000] * 59 + [2_000]
    opens = [*closes[:-1], 10.7]
    row = panel.extra_inputs(bars(closes, volumes, opens))
    assert set(row) == set(panel.EXTRA)
    assert row["return_1"] == pytest.approx(10.5 / 10.623465 - 1)
    assert row["return_5"] == pytest.approx(10.5 / 10.0 - 1)
    assert row["gap"] == pytest.approx(10.7 / 10.623465 - 1)
    assert row["dist_to_ceiling"] == pytest.approx(10.623465 * 1.07 / 10.5 - 1)
    assert row["range_pct"] == pytest.approx((10.7 * 1.02 - 10.5 * 0.99) / 10.5)
    assert row["upper_shadow"] == pytest.approx((10.7 * 1.02 - 10.7) / 10.5)
    assert row["lower_shadow"] == pytest.approx((10.5 - 10.5 * 0.99) / 10.5)
    assert (row["limit_up_days"], row["limit_down_days"]) == (1, 1)
    assert row["max_return_20"] == pytest.approx(0.069)
    assert row["drawdown_60"] == pytest.approx(10.5 / 11.37416 - 1)
    assert row["volume_change_1"] == pytest.approx(math.log(2))
    turnovers = [c * v for c, v in zip(closes[-20:], volumes[-20:], strict=True)]
    assert row["log_turnover"] == pytest.approx(math.log(sum(turnovers) / 20))
    changes = [b / a - 1 for a, b in zip(closes[-21:-1], closes[-20:], strict=True)]
    amihud = sum(abs(r) / t for r, t in zip(changes, turnovers, strict=True)) / 20
    assert row["amihud"] == pytest.approx(math.log(amihud))


def test_a_day_beyond_max_move_is_an_ex_rights_date() -> None:
    # t itself 10% down: the one-day inputs are empty; inside the window: left out of the counts and the maximum
    on_t = panel.extra_inputs(bars([10.0] * 30 + [9.0]))
    assert on_t["return_1"] is None and on_t["gap"] is None and on_t["dist_to_ceiling"] is None
    assert on_t["limit_down_days"] == 0 and on_t["max_return_20"] == 0.0
    inside = panel.extra_inputs(bars([10.0] * 20 + [11.0] * 11))  # +10%, then flat
    assert inside["return_1"] == 0.0 and inside["limit_up_days"] == 0 and inside["max_return_20"] == 0.0


def test_the_extra_inputs_need_their_bars() -> None:
    one = panel.extra_inputs(bars([10.0]))
    assert one["range_pct"] is not None and one["log_turnover"] is not None
    assert all(one[name] is None for name in ("return_1", "gap", "volume_change_1", "return_5", "drawdown_60"))
    short = panel.extra_inputs(bars([10.0] * 20))  # 19 changes: no 20-session count yet
    assert short["return_5"] == 0.0 and short["limit_up_days"] is None and short["amihud"] is None
    assert panel.extra_inputs(bars([10.0] * 21))["amihud"] is None  # no move at all: no illiquidity to log
    halted = panel.extra_inputs(bars([10.0] * 3, [1_000, 0, 1_000]))
    assert halted["volume_change_1"] is None


def test_a_row_equals_the_live_run(engine: Engine) -> None:
    """The live path (screen, then the last HISTORY_SESSIONS bars, then build_report) and the panel agree on t."""
    days = seed(engine, "AAA", 400)
    seed(engine, "BBB", 400, phase=1.0)
    seed(engine, "CCC", 400, phase=2.0)
    seed(engine, "TINY", 400, volume=10)  # far below MIN_TURNOVER
    t = days[-10]
    live = screen(engine, t)
    with Session(engine) as session:
        history = {symbol: get_history(session, symbol, t) for symbol in live}
    assert all(len(rows) == HISTORY_SESSIONS for rows in history.values())  # the window is cut, not all 391 bars
    report = build_report(history, dict.fromkeys(live, dt.date.min), ENGINE)
    rows = at(build(engine), t)
    assert sorted(rows) == live == ["AAA", "BBB", "CCC"]
    for result in report.symbols:
        row = rows[result.symbol]
        assert row["score"] == result.score and row["turnover"] == pytest.approx(result.turnover)
        for indicator in result.indicators:
            name = panel.INPUTS.get(indicator.id)
            if name and indicator.status == IndicatorStatus.SCORED:
                assert row[name] == pytest.approx(indicator.raw[name]), name


def test_a_row_has_the_entry_setup_of_its_window(engine: Engine) -> None:
    """The panel's setup is `candidates.setup_inputs` on the window up to t (it keeps the last SETUP_SESSIONS rows)."""
    days = seed(engine, "AAA", 300)
    t = days[-1]
    row = at(build(engine), t)["AAA"]
    window = panel.load_prices(engine)["AAA"][-HISTORY_SESSIONS:]
    assert {name: row[name] for name in panel.SETUP} == panel.setup_row(window, ENGINE, every_day)
    assert row["w_macd"] is not None and row["entry_setup"] in (0, 1)


def test_score_history_is_the_panels_score_of_the_last_sessions(engine: Engine) -> None:
    """Oldest first, the last on t; None before a symbol enters the universe; nothing after t is read."""
    days = seed(engine, "AAA", 100)
    seed(engine, "BBB", 100, phase=1.0)
    with engine.begin() as connection:  # BBB too illiquid until 5 sessions before t: outside the universe
        connection.execute(
            text("UPDATE vn_stock_prices SET volume = 10 WHERE symbol = 'BBB' AND date < :d"), {"d": days[75]}
        )
    t = days[89]
    rows = build(engine, end=t)
    history = panel.score_history(panel.load_prices(engine), t, every_day, ENGINE)
    assert sorted(history) == ["AAA", "BBB"]
    assert history["AAA"] == [at(rows, day)["AAA"]["score"] for day in days[70:90]]
    assert history["AAA"][-1] is not None
    assert history["BBB"][:5] == [None] * 5 and history["BBB"][-1] is not None


def test_score_history_skips_a_refused_session_and_ends_on_t(engine: Engine) -> None:
    """A session `screen` would refuse takes no slot: the 20 are the 19 accepted ones before t, then t."""
    days = seed(engine, "AAA", 100)
    t, refused = days[89], days[85]
    rows = build(engine, end=t)
    history = panel.score_history(panel.load_prices(engine), t, lambda day: day != refused, ENGINE)
    expected = [day for day in days[69:90] if day != refused]
    assert history["AAA"] == [at(rows, day)["AAA"]["score"] for day in expected]


def test_score_history_pads_the_front_when_few_sessions_are_accepted(engine: Engine) -> None:
    days = seed(engine, "AAA", 100)
    t = days[89]
    history = panel.score_history(panel.load_prices(engine), t, lambda day: day >= days[85], ENGINE)
    assert history["AAA"][:15] == [None] * 15 and len(history["AAA"]) == 20
    assert history["AAA"][-1] == at(build(engine, end=t), t)["AAA"]["score"]


@pytest.mark.parametrize("count", [1, 29, 30])
def test_score_history_of_a_short_store_keeps_20_slots(engine: Engine, count: int) -> None:
    """Fewer stored sessions than the 20 and the margin: the replay starts at the first one, the front is padded."""
    days = seed(engine, "AAA", count)
    history = panel.score_history(panel.load_prices(engine), days[-1], every_day, ENGINE)
    assert len(history["AAA"]) == 20
    assert history["AAA"][: 20 - min(count, 20)] == [None] * (20 - min(count, 20))


def test_score_history_of_nothing_stored() -> None:
    assert panel.score_history({}, dt.date(2026, 11, 10), every_day, ENGINE) == {}


def test_no_bar_after_t_changes_the_inputs(engine: Engine) -> None:
    days = seed(engine, "AAA", 120)
    t = days[90]  # t+20 is stored
    before = at(build(engine), t)["AAA"]
    with engine.begin() as connection:
        connection.execute(text("UPDATE vn_stock_prices SET close = close * 1.05 WHERE date > :t"), {"t": t})
    after = at(build(engine), t)["AAA"]
    assert {k: v for k, v in after.items() if k not in panel.LABELS} == {
        k: v for k, v in before.items() if k not in panel.LABELS
    }
    assert after["fwd_return_20"] != before["fwd_return_20"]


def test_the_universe_is_the_screens(engine: Engine) -> None:
    days = seed(engine, "AAA", 60)
    for n in range(10):  # ten, so HALT's one missing bar stays within MIN_COVERAGE
        seed(engine, f"TINY{n}", 60, volume=10)
    seed(engine, "HALT", 59)  # no bar on the last day
    with engine.begin() as connection:  # traded nothing on day 30
        connection.execute(
            text("UPDATE vn_stock_prices SET volume = 0 WHERE symbol = 'AAA' AND date = :d"), {"d": days[30]}
        )
    rows = build(engine)
    assert sorted(at(rows, days[-1])) == ["AAA"]
    assert sorted(at(rows, days[30])) == ["HALT"]  # TINY never: 10 x ~10 thousand VND is far below MIN_TURNOVER


def test_labels(engine: Engine) -> None:
    days = seed(engine, "AAA", 100)
    seed(engine, "BBB", 100, phase=3.0)
    rows = build(engine, start=days[70])
    assert {row["date"] for row in rows} == set(days[70:])
    for row in rows:
        if row["date"] > days[-HORIZON - 1]:  # t+20 not stored yet
            assert all(row[label] is None for label in panel.LABELS)
    for day in days[70:-HORIZON]:  # two symbols: the better one is above all the others, the other a hit only at +20%
        pair = sorted(at(rows, day).values(), key=lambda row: row["fwd_return_20"])
        assert [row["top20_20"] for row in pair] == [int(pair[0]["fwd_return_20"] >= 0.2), 1]
    t = at(rows, days[70])
    a, b = t["AAA"]["fwd_return_20"], t["BBB"]["fwd_return_20"]
    assert t["AAA"]["excess_return_20"] == pytest.approx((a - b) / 2)
    assert t["AAA"]["beat_median"] + t["BBB"]["beat_median"] == 1


def test_an_empty_session_is_skipped(engine: Engine) -> None:
    seed(engine, "TINY", 30, volume=10)
    assert build(engine) == []


def test_a_session_the_screen_refuses_is_skipped(engine: Engine) -> None:
    days = seed(engine, "AAA", 30)
    seed(engine, "BBB", 30, phase=1.0)
    seed(engine, "CCC", 30, phase=2.0)
    with engine.begin() as connection:  # a partial sync on day 20: 1 of the 3 symbols
        connection.execute(text("DELETE FROM vn_stock_prices WHERE symbol <> 'AAA' AND date = :d"), {"d": days[20]})
    kept = {row["date"] for row in build(engine, working=lambda day: day != days[25])}
    assert days[20] not in kept and days[25] not in kept  # the partial sync, and a day off
    assert {days[19], days[21], days[24], days[26]} <= kept


# The Python label of the panel equals the SQL label of the decisions on every rule of `_FILL` (test_outcome.py).
Bars = dict[str, tuple[dict[dt.date, float], dict[dt.date, float]]]  # symbol -> (closes, opens that differ)


def universe(*finals: float) -> Bars:
    """Liquid symbols U0, U1, ... from 10.0 to each final close on t+20."""
    return {f"U{n}": (walk(10.0, final), {}) for n, final in enumerate(finals)}


def without(day: dt.date, closes: dict[dt.date, float]) -> dict[dt.date, float]:
    return {d: c for d, c in closes.items() if d != day}


CROWD = (10.1, 10.2, 10.3, 10.4, 10.5)
GAP = [day for day in S if day != S[3]]  # the stored sessions when S[3] has no bar for anyone
# name -> (bars, holidays, the sessions M trades: the calendar of stored dates)
SCENARIOS: dict[str, tuple[Bars, tuple[dt.date, ...], list[dt.date]]] = {
    "ranked": (universe(*CROWD, 10.6, 10.9), (), S),
    "tie at the cutoff": (universe(*CROWD[:4], 10.6, 10.6), (), S),
    "twenty percent below the cutoff": (universe(12.0, 11.9999, 12.1, 12.2, 12.3, 12.4), (), S),
    **{
        f"exact {first} to {last}": ({"X": (walk(first, last), {})} | universe(*CROWD), (), S)
        for first, last in [(10.0, 11.0), (12.5, 13.75), (45.6, 50.16), (0.7, 0.77), (10.0, 10.9999)]
    },
    "open of t+1": ({"X": (walk(10.0, 11.0), {S[1]: 10.5})} | universe(*CROWD), (), S),
    "ceiling kept": ({"X": (walk(10.7, 10.7) | {S[0]: 10.0}, {})} | universe(*CROWD), (), S),
    "gap left empty": ({"X": (walk(11.0, 11.0) | {S[0]: 10.0}, {})} | universe(*CROWD), (), S),
    "missing bar": ({"X": (without(S[5], walk(10.0, 10.5)), {})} | universe(*CROWD), (), S),
    "halted on t+20": ({"X": (without(S[HORIZON], walk(10.0, 10.5, extra=1)), {})} | universe(*CROWD), (), S),
    "t+20 not stored": ({"X": (dict(list(walk(10.0, 10.5).items())[:HORIZON]), {})}, (), S[:HORIZON]),
    # a session the sync missed for every symbol: stored dates skip it, the calendar does not
    "session missed": ({"X": (without(S[3], walk(10.0, 10.5, extra=1)), {})}, (), GAP),
    # a holiday: missing from the stored dates and off in the calendar
    "holiday": ({"X": (dict(zip(GAP, walk(10.0, 10.5).values(), strict=False)), {})}, (S[3],), GAP),
}


@pytest.mark.parametrize(("market", "days_off", "calendar"), SCENARIOS.values(), ids=SCENARIOS)
def test_the_python_label_equals_the_sql_one(
    engine: Engine, market: Bars, days_off: tuple[dt.date, ...], calendar: list[dt.date]
) -> None:
    def is_working_day(day: dt.date) -> bool:
        return day.weekday() < 5 and day not in days_off

    rows = [
        {"symbol": symbol, "date": day, "open": opens.get(day, close), "close": close, "volume": LIQUID}
        for symbol, (closes, opens) in market.items()
        for day, close in closes.items()
    ] + [{"symbol": "M", "date": day, "open": 1.0, "close": 1.0, "volume": 1} for day in calendar]
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO vn_stock_prices (symbol, source, unit, date, open, high, low, close, volume)"
                " VALUES (:symbol, 'test', 'thousand VND', :date, :open, :close, :close, :close, :volume)"
            ),
            rows,
        )
        connection.execute(
            text(
                "INSERT INTO vn_stock_decisions (date, symbol, model_name, decider, decision, probability, input)"
                " VALUES (:day, :symbol, 'fake/model', 'llm', 'buy', 0.6, '{}')"
            ),
            [{"day": S[0], "symbol": symbol} for symbol in market],
        )
        fill_outcomes(connection, is_working_day)
        query = "SELECT symbol, return_20, percentile_20, hit, hit10_20 FROM vn_stock_decisions"
        stored = {row.symbol: tuple(row[1:]) for row in connection.execute(text(query))}
    sessions = sorted({row["date"] for row in rows})
    prices = {
        symbol: {
            row["date"]: Price.model_validate({**row, "source": "test", "high": 1, "low": 1})
            for row in rows
            if row["symbol"] == symbol
        }
        for symbol in market
    }
    outcomes = {symbol: outcome(sessions, 0, prices[symbol], is_working_day) for symbol in market}
    python = rank({symbol: known for symbol, known in outcomes.items() if known is not None})
    expected = {symbol: tuple(label) if (label := python.get(symbol)) else (None,) * 4 for symbol in market}

    def rounded(
        table: dict[str, tuple],
    ) -> dict[str, tuple]:  # numeric division: the float may differ in its last digit
        return {key: (None if value[0] is None else round(value[0], 12), *value[1:]) for key, value in table.items()}

    assert rounded(expected) == rounded(stored)


def check(engine: Engine, skip: tuple[dt.date, ...] = ()) -> tuple[int, list[str]]:
    return panel.lookahead_check(engine, ENGINE, panel.load_prices(engine), skip)


def test_the_lookahead_check(engine: Engine) -> None:
    days = seed(engine, "AAA", 300)
    seed(engine, "BBB", 300, phase=1.0)
    assert check(engine) == (0, [])  # nothing stored: nothing proven
    for t in days[-3:]:
        with Session(engine) as session:
            history = {symbol: get_history(session, symbol, t) for symbol in screen(engine, t)}
        store(build_report(history, dict.fromkeys(history, dt.date.min), ENGINE), engine)
    assert check(engine) == (3, [])

    def edit(sql: str) -> list[str]:
        with engine.begin() as connection:
            connection.execute(text(sql), {"t": days[-1]})
        return check(engine)[1]

    # #12 (the 9th element since the table of 2026-12-03) in its form before #33: the gated value, no `up_day`
    old_form = (
        "UPDATE vn_stock_rankings SET indicators = jsonb_set(indicators, '{8,raw}', jsonb_build_object("
        "'volume_vs_average', CASE WHEN (indicators->8->'raw'->>'up_day')::float = 1"
        " THEN indicators->8->'raw'->'volume_vs_average' ELSE '0'::jsonb END)) WHERE date = :t"
    )
    assert edit(old_form) == []
    wrong = edit(
        "UPDATE vn_stock_rankings SET indicators = jsonb_set(indicators, '{8,raw,volume_vs_average}', '99')"
        " WHERE date = :t AND symbol = 'AAA'"
    )
    assert len(wrong) == 1 and "AAA #12" in wrong[0]
    assert check(engine, (days[-1],)) == (2, [])  # an explained session is left out
    extra = edit(
        "UPDATE vn_stock_rankings SET indicators = jsonb_set(indicators, '{0,raw,extra}', '\"x\"')"
        " WHERE date = :t AND symbol = 'BBB'"
    )
    assert len(extra) == 2 and any("BBB #1" in line for line in extra)
    # a row scored with another table (here an older one, with #4 that today's table dropped) is not compared
    older = edit(
        "UPDATE vn_stock_rankings SET metadata = '{\"weights\": []}',"
        ' indicators = indicators || \'[{"id": 4, "raw": {"sma50_change": 0.01}}]\' WHERE date = :t'
    )
    assert older == [] and check(engine)[0] == 2
    with engine.begin() as connection:
        connection.execute(  # back to today's table, without the #4 added above
            text(
                "UPDATE vn_stock_rankings SET metadata = CAST(:meta AS jsonb), indicators = indicators - -1"
                " WHERE date = :t"
            ),
            {"meta": META, "t": days[-1]},
        )
    gone = edit("UPDATE vn_stock_prices SET volume = 0 WHERE symbol = 'BBB' AND date = :t")
    assert any("BBB: stored, but not in the replayed universe" in line for line in gone)
