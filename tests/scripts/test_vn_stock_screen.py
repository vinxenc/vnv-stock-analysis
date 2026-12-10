import datetime as dt
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from libs.constants import MIN_TURNOVER, NO_DATA, NOT_DUE
from libs.constants import TURNOVER_SESSIONS as SESSIONS
from libs.db.models import Price, ScreenHistory
from scripts import vn_stock_daily_price_store as price_store
from scripts import vn_stock_screen
from scripts.vn_stock_latest_price_retrieval import read_symbols
from scripts.vn_stock_screen import SESSION_FILE, main, next_session, screen

TODAY = dt.date(2026, 10, 23)  # a fixed day in the past, so main()'s default (the real today) never equals it


def store(engine: Engine, *rows: tuple[str, float, int, dt.date]) -> None:
    """(symbol, close, volume, date) rows; prices are in thousand VND, so turnover = close × volume."""
    with Session(engine) as session:
        for symbol, close, volume, date in rows:
            ohlc = dict(open=close, high=close, low=close, close=close)
            session.add(Price.model_validate(dict(symbol=symbol, date=date, source="A", volume=volume, **ohlc)))
        session.commit()


def screened(engine: Engine, *days: dt.date) -> None:
    """Put `days` in the screen history, as earlier runs would have."""
    with Session(engine) as session:
        session.add_all(ScreenHistory(date=day) for day in days)
        session.commit()


def history(engine: Engine) -> list[dt.date]:
    with Session(engine) as session:
        return sorted(row.date for row in session.exec(select(ScreenHistory)))


def test_screen_keeps_exactly_the_threshold_and_drops_below_and_halted(engine: Engine) -> None:
    assert MIN_TURNOVER == 5_000_000
    store(
        engine,
        ("AAA", 10_000, 500, TODAY),  # exactly 5 billion VND: kept
        ("BBB", 10_000, 499, TODAY),  # just below
        ("CCC", 50, 0, TODAY),  # halted
        ("DDD", 10, 3_000_000, TODAY),  # 30 billion VND: kept
    )
    assert screen(engine, TODAY) == ["AAA", "DDD"]


def days(count: int, end: dt.date = TODAY) -> list[dt.date]:
    """`count` consecutive days ending on `end`."""
    return [end - dt.timedelta(days=count - 1 - i) for i in range(count)]


YESTERDAY = TODAY - dt.timedelta(days=1)


def test_screen_averages_the_last_20_sessions(engine: Engine) -> None:
    assert SESSIONS == 20
    old = TODAY - dt.timedelta(days=30)
    store(
        engine,
        # AAA: 19 quiet days + today 5 billion x 20 = average above the threshold, no matter how quiet the rest was
        *[("AAA", 10_000, 0, d) for d in days(19, YESTERDAY)],
        ("AAA", 10_000, 10_000, TODAY),  # 100 billion today, average = 5 billion: kept
        # BBB: a huge day older than 20 sessions does not count
        ("BBB", 20_000, 10_000_000, old),
        *[("BBB", 10_000, 450, d) for d in days(20)],  # 4.5 billion on each of the last 20: dropped, unless the old day
        # CCC: one big day (today) among 20 quiet ones: average 4.75 billion, dropped
        *[("CCC", 1, 1, d) for d in days(19, YESTERDAY)],
        ("CCC", 10_000, 9_500, TODAY),
    )
    assert screen(engine, TODAY) == ["AAA"]


def test_screen_needs_a_row_today(engine: Engine) -> None:
    others = [f"S{i:02d}" for i in range(9)]  # 9 of the 10 symbols of yesterday are still there: complete enough
    store(engine, ("BBB", 10, 3_000_000, YESTERDAY), *[(code, 10, 3_000_000, YESTERDAY) for code in others])
    store(engine, ("AAA", 10, 3_000_000, TODAY), *[(code, 10, 3_000_000, TODAY) for code in others])  # BBB has no bar
    assert screen(engine, TODAY) == ["AAA", *others]


@pytest.mark.parametrize("stored_date", [TODAY - dt.timedelta(days=1), TODAY + dt.timedelta(days=1)])
def test_screen_fails_when_newest_session_is_not_today(engine: Engine, stored_date: dt.date) -> None:
    store(engine, ("AAA", 10, 3_000_000, stored_date))
    with pytest.raises(RuntimeError, match="late or failed"):
        screen(engine, TODAY)


def test_screen_fails_when_a_partial_sync_stored_few_symbols_today(engine: Engine) -> None:
    store(engine, *[(f"S{i:02d}", 10, 3_000_000, YESTERDAY) for i in range(10)])
    store(engine, *[(f"S{i:02d}", 10, 3_000_000, TODAY) for i in range(8)])  # 8 of 10: under 90%
    with pytest.raises(RuntimeError, match="sync is incomplete"):
        screen(engine, TODAY)


def test_screen_a_new_symbol_does_not_make_up_for_a_missing_one(engine: Engine) -> None:
    store(engine, *[(f"S{i:02d}", 10, 3_000_000, YESTERDAY) for i in range(10)])
    store(engine, *[(f"S{i:02d}", 10, 3_000_000, TODAY) for i in range(8)])
    store(engine, ("NEW1", 10, 3_000_000, TODAY), ("NEW2", 10, 3_000_000, TODAY))  # 10 bars today, but only 8 of 10
    with pytest.raises(RuntimeError, match="sync"):
        screen(engine, TODAY)


def test_screen_accepts_a_sync_that_stored_enough_symbols(engine: Engine) -> None:
    store(engine, *[(f"S{i:02d}", 10, 3_000_000, YESTERDAY) for i in range(10)])
    store(engine, *[(f"S{i:02d}", 10, 3_000_000, TODAY) for i in range(9)])  # 9 of 10: exactly 90%
    assert len(screen(engine, TODAY)) == 9


def test_screen_fails_on_empty_table(engine: Engine) -> None:
    with pytest.raises(RuntimeError, match="None"):
        screen(engine, TODAY)


def test_main_writes_csv_that_read_symbols_reads(tmp_path: Path, engine: Engine) -> None:
    store(engine, ("BBB", 10, 3_000_000, TODAY), ("AAA", 10, 3_000_000, TODAY), ("CCC", 1, 1, TODAY))
    path = tmp_path / "out" / "liquid_symbols.csv"
    assert main(path, engine, TODAY) == 0
    assert read_symbols(path) == ["AAA", "BBB"]


def test_main_nobody_liquid_is_no_data(tmp_path: Path, engine: Engine) -> None:
    store(engine, ("AAA", 1, 1, TODAY))
    path = tmp_path / "liquid_symbols.csv"
    assert main(path, engine, TODAY) == NO_DATA
    assert NO_DATA == 4
    assert not path.exists()


def test_screen_drops_a_symbol_halted_today_even_with_a_high_average(engine: Engine) -> None:
    store(engine, *[("AAA", 20_000, 20_000, d) for d in days(19, YESTERDAY)], ("AAA", 20_000, 0, TODAY))  # avg 380 bn
    store(engine, ("BBB", 10, 3_000_000, TODAY))
    assert screen(engine, TODAY) == ["BBB"]


def test_main_removes_an_old_shortlist_when_nobody_is_liquid(tmp_path: Path, engine: Engine) -> None:
    path = tmp_path / "liquid_symbols.csv"
    path.write_text("code\nOLD\n", encoding="utf-8")
    screened(engine, YESTERDAY)
    store(engine, ("AAA", 1, 1, TODAY))
    assert main(path, engine, TODAY) == NO_DATA
    assert not path.exists()
    assert history(engine) == [YESTERDAY]  # a failed screen leaves the session due: the next run retries it


def test_main_removes_an_old_shortlist_when_the_session_is_stale(tmp_path: Path, engine: Engine) -> None:
    path = tmp_path / "liquid_symbols.csv"
    path.write_text("code\nOLD\n", encoding="utf-8")
    screened(engine, YESTERDAY)
    store(engine, ("AAA", 10, 3_000_000, YESTERDAY))  # no bar on TODAY yet
    with pytest.raises(RuntimeError, match="late or failed"):
        main(path, engine, TODAY)
    assert not path.exists()
    assert history(engine) == [YESTERDAY]


def freeze(monkeypatch: pytest.MonkeyPatch, utc: dt.datetime) -> None:
    """Make main()'s clock read `utc` (a naive UTC time)."""

    class FakeDatetime(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:
            return utc.replace(tzinfo=dt.UTC).astimezone(tz)

    monkeypatch.setattr(vn_stock_screen, "dt", SimpleNamespace(datetime=FakeDatetime, timedelta=dt.timedelta))


def test_main_defaults_to_the_newest_closed_session(
    tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    freeze(monkeypatch, dt.datetime(2026, 10, 23, 18, 0))  # 01:00 on Saturday the 24th in Vietnam: Friday has closed
    store(engine, ("AAA", 10, 3_000_000, TODAY))
    path = tmp_path / "liquid_symbols.csv"
    assert main(path, engine) == 0
    assert (path.parent / SESSION_FILE).read_text(encoding="utf-8") == TODAY.isoformat()


def test_main_delayed_past_midnight_does_not_screen_a_session_still_to_trade(
    tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monday, tuesday = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    screened(engine, monday)
    store(engine, ("AAA", 10, 3_000_000, monday))
    path = tmp_path / "liquid_symbols.csv"
    freeze(monkeypatch, dt.datetime(2026, 12, 7, 22, 9))  # Monday's cron, run at 05:09 on Tuesday in Vietnam
    assert main(path, engine) == NOT_DUE
    store(engine, ("AAA", 10, 3_000_000, tuesday))
    freeze(monkeypatch, dt.datetime(2026, 12, 8, 7, 45))  # 14:45 in Vietnam: Tuesday's closing auction is over
    assert main(path, engine) == 0
    assert (path.parent / SESSION_FILE).read_text(encoding="utf-8") == tuesday.isoformat()


def test_screen_a_past_session_ignores_the_newer_ones(engine: Engine) -> None:
    """A run that is behind screens an older session: bars after it must not change its shortlist."""
    later = TODAY + dt.timedelta(days=3)
    store(
        engine,
        ("AAA", 10, 3_000_000, YESTERDAY),
        ("BBB", 10, 800_000, YESTERDAY),  # 8 billion, then ~0 on TODAY: average 4 billion
        ("AAA", 10, 3_000_000, TODAY),  # liquid on TODAY ...
        ("BBB", 1, 1, TODAY),  # ... and BBB is not
        ("AAA", 10, 0, later),  # the later session flips both
        ("BBB", 20_000, 10_000_000, later),
    )
    assert screen(engine, TODAY) == ["AAA"]
    assert screen(engine, later) == ["BBB"]


@pytest.mark.parametrize(
    ("last", "expected"),
    [
        (dt.date(2026, 11, 5), dt.date(2026, 11, 6)),  # Thursday -> Friday
        (dt.date(2026, 11, 6), dt.date(2026, 11, 9)),  # Friday -> Monday: the weekend is skipped
        (dt.date(2026, 4, 29), dt.date(2026, 5, 4)),  # Wednesday -> Monday: 30/4 and 1/5 are holidays, then a weekend
    ],
)
def test_next_session_skips_weekends_and_holidays(last: dt.date, expected: dt.date) -> None:
    assert next_session(last) == expected


def test_main_screens_the_day_after_the_history_and_leaves_the_recording_to_the_analysis(
    tmp_path: Path, engine: Engine
) -> None:
    assert YESTERDAY.weekday() == 3 and TODAY.weekday() == 4  # Thursday, Friday
    screened(engine, YESTERDAY)
    store(engine, ("AAA", 10, 3_000_000, YESTERDAY), ("AAA", 10, 3_000_000, TODAY))
    path = tmp_path / "liquid_symbols.csv"
    assert main(path, engine, TODAY) == 0
    assert read_symbols(path) == ["AAA"]
    assert (tmp_path / SESSION_FILE).read_text(encoding="utf-8") == TODAY.isoformat()
    assert history(engine) == [YESTERDAY]  # not yet: only vn_stock_analyze records it


def test_main_has_nothing_to_do_when_the_next_session_is_after_today(tmp_path: Path, engine: Engine) -> None:
    screened(engine, TODAY)  # a Friday: the next session is Monday
    store(engine, ("AAA", 10, 3_000_000, TODAY))
    path = tmp_path / "liquid_symbols.csv"
    path.write_text("code\nOLD\n", encoding="utf-8")
    for today in (
        TODAY,
        TODAY + dt.timedelta(days=1),
        TODAY + dt.timedelta(days=2),
    ):  # same day again, Saturday, Sunday
        assert main(path, engine, today) == NOT_DUE
        assert not path.exists()  # the old shortlist is gone, nothing new written
    assert NOT_DUE == 5
    assert history(engine) == [TODAY]


def test_main_catches_up_one_session_at_a_time(tmp_path: Path, engine: Engine) -> None:
    """The cron was dropped: Friday, Monday and Tuesday are due and all stored. Each run does the oldest one, with the
    shortlist of that session only."""
    monday, tuesday = TODAY + dt.timedelta(days=3), TODAY + dt.timedelta(days=4)
    screened(engine, YESTERDAY)
    store(
        engine,
        *[("A", 10, 3_000_000, day) for day in (YESTERDAY, TODAY, tuesday)],
        ("A", 10, 0, monday),  # A is halted on Monday
        ("B", 10, 1, YESTERDAY),
        ("B", 10, 1, TODAY),
        ("B", 10, 30_000_000, monday),  # B trades a lot on Monday and Tuesday
        ("B", 10, 30_000_000, tuesday),
    )
    path = tmp_path / "liquid_symbols.csv"
    for session_screened, expected in ((TODAY, ["A"]), (monday, ["B"]), (tuesday, ["A", "B"])):
        assert main(path, engine, tuesday) == 0
        assert read_symbols(path) == expected
        assert (tmp_path / SESSION_FILE).read_text(encoding="utf-8") == session_screened.isoformat()
        screened(engine, session_screened)  # as vn_stock_analyze does once the ranking is stored
    assert main(path, engine, tuesday) == NOT_DUE


@pytest.fixture
def before_test(engine: Engine) -> Engine:
    """Runs before `test_screen`: fills the empty test database with real DNSE history of HPG and AAM (tests/data),
    independent of the seed migration. Put any other setup that test needs here."""
    price_store.main(Path("tests/data/prices_hpg_aam.json"), engine)
    return engine


def test_screen(before_test: Engine) -> None:
    """HPG trades ~395 billion VND a session on average, AAM ~0.02 billion: only HPG passes."""
    assert screen(before_test, dt.date(2026, 10, 29)) == ["HPG"]


def test_run_as_script(tmp_path: Path, engine: Engine, pg_url: str) -> None:
    """The real entry point: argv, DATABASE_URL and the crash on a stale session (exit 1, not 4)."""
    store(engine, ("AAA", 10, 3_000_000, TODAY))
    env = {**os.environ, "DATABASE_URL": pg_url.replace("postgresql+psycopg://", "postgres://")}
    cmd = [sys.executable, "-m", "scripts.vn_stock_screen", str(tmp_path / "liquid_symbols.csv")]
    result = subprocess.run(cmd, capture_output=True, cwd=Path(__file__).parents[2], env=env)
    assert result.returncode == 1
    assert b"late or failed" in result.stderr
