import datetime as dt

import pytest
from sqlalchemy import Engine, text

from libs.decision.outcome import HORIZON, REFRESH_SESSIONS, fill_outcomes, universe_labels

# 24 market sessions from Monday 2026-09-07, weekdays without a public holiday (the script tests use the real calendar);
# MARKET trades on all of them, so they are the calendar.
FIRST = dt.date(2026, 9, 7)
S = [day for day in (FIRST + dt.timedelta(days=n) for n in range(40)) if day.weekday() < 5][:24]
LIQUID = 100_000_000  # close × volume far above MIN_TURNOVER even at a close of 0.7
END = HORIZON  # t+20 of a decision on S[0]


def bars(
    engine: Engine,
    symbol: str,
    closes: dict[dt.date, float],
    opens: dict[dt.date, float] | None = None,
    volume: int = LIQUID,
) -> None:
    rows = [
        {"symbol": symbol, "date": day, "open": (opens or {}).get(day, close), "close": close, "volume": volume}
        for day, close in closes.items()
    ]
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO vn_stock_prices (symbol, source, unit, date, open, high, low, close, volume)"
                " VALUES (:symbol, 'test', 'thousand VND', :date, :open, :close, :close, :close, :volume)"
            ),
            rows,
        )


def walk(first: float, last: float, start: int = 0, extra: int = 0) -> dict[dt.date, float]:
    """Closes from S[start]: `first` on t and t+1 (so the open of t+1 is `first` too), then evenly (in log) to `last`
    on t+20, kept for `extra` more sessions. Every one-day move is small."""
    steps = [first * (last / first) ** (k / (HORIZON - 1)) for k in range(1, HORIZON - 1)]
    closes = [first, first, *steps, last, *[last] * extra]
    return dict(zip(S[start:], closes, strict=False))


def stock(engine: Engine, symbol: str, first: float, last: float, **kwargs: int) -> None:
    bars(engine, symbol, walk(first, last, **kwargs))


def decide(engine: Engine, symbol: str, day: dt.date = S[0], model: str = "fake/model") -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO vn_stock_decisions (date, symbol, model_name, decider, decision, probability, input)"
                " VALUES (:day, :symbol, :model, 'llm', 'buy', 0.6, '{}')"
            ),
            {"day": day, "symbol": symbol, "model": model},
        )


def outcomes(engine: Engine) -> dict[tuple[str, str], tuple]:
    """(symbol, model) -> (return_20, percentile_20, hit, hit10_20)."""
    with engine.connect() as connection:
        query = "SELECT symbol, model_name, return_20, percentile_20, hit, hit10_20 FROM vn_stock_decisions"
        return {(row[0], row[1]): tuple(row[2:]) for row in connection.execute(text(query))}


def hits(engine: Engine) -> dict[str, bool | None]:
    return {symbol: values[2] for (symbol, _), values in outcomes(engine).items()}


def fill(engine: Engine, days_off: tuple[dt.date, ...] = ()) -> tuple[int, int]:
    """`days_off`: holidays on top of the weekends."""
    with engine.begin() as connection:
        return fill_outcomes(connection, lambda day: day.weekday() < 5 and day not in days_off)


@pytest.fixture
def market(engine: Engine) -> Engine:
    bars(engine, "MARKET", dict.fromkeys(S, 10.0), volume=1)  # the calendar, too illiquid to be in the universe
    return engine


def test_a_due_decision_gets_its_outcome(market: Engine) -> None:
    for n, symbol in enumerate("ABCDEF", start=1):  # +1% to +6%
        stock(market, symbol, 10.0, 10.0 + n / 10, extra=3)  # the sessions after t+20 are not used
    decide(market, "F")
    decide(market, "A")
    assert fill(market) == (2, 0, 0, 0)
    assert outcomes(market) == {
        ("F", "fake/model"): (pytest.approx(0.06), 1.0, True, False),  # above the 5 others
        ("A", "fake/model"): (pytest.approx(0.01), 0.0, False, False),
    }


def test_only_the_top_20_percent_of_the_universe_is_a_hit(market: Engine) -> None:
    symbols = [f"S{n:02}" for n in range(1, 12)]  # 11 symbols, +1% to +11%: 10 others each
    for n, symbol in enumerate(symbols, start=1):
        stock(market, symbol, 10.0, 10.0 + n / 10)
        decide(market, symbol)
    assert fill(market) == (11, 0, 0, 0)
    assert [symbol for symbol, hit in sorted(hits(market).items()) if hit] == ["S10", "S11"]
    assert outcomes(market)[("S09", "fake/model")][1] == 0.8  # exactly at the 80th percentile: not above it


def test_a_tie_at_the_cutoff_is_not_above_it(market: Engine) -> None:
    for n, symbol in enumerate("ABCD", start=1):
        stock(market, symbol, 10.0, 10.0 + n / 10)
    stock(market, "E", 10.0, 10.6)
    stock(market, "F", 10.0, 10.6)  # E and F share the top: 4 of the 5 others below each, not more than 4
    decide(market, "E")
    decide(market, "F")
    fill(market)
    assert hits(market) == {"E": False, "F": False}


@pytest.mark.parametrize(("last", "hit"), [(12.0, True), (11.9999, False)])
def test_twenty_percent_is_a_hit_even_below_the_cutoff(market: Engine, last: float, hit: bool) -> None:
    for n, symbol in enumerate("BCDEF", start=1):
        stock(market, symbol, 10.0, 12.0 + n / 10)  # +21% to +25%: A is the lowest of the universe
    stock(market, "A", 10.0, last)
    decide(market, "A")
    fill(market)
    assert hits(market) == {"A": hit}


@pytest.mark.parametrize(
    ("first", "last", "hit10"),
    [(10.0, 11.0, True), (12.5, 13.75, True), (45.6, 50.16, True), (0.7, 0.77, True), (10.0, 10.9999, False)],
)
def test_exactly_ten_percent_from_the_close_of_t_is_a_hit10(
    market: Engine, first: float, last: float, hit10: bool
) -> None:
    stock(market, "HPG", first, last)
    decide(market, "HPG")
    fill(market)
    assert outcomes(market)[("HPG", "fake/model")][3] is hit10


def test_the_return_is_bought_at_the_open_of_the_next_session(market: Engine) -> None:
    bars(market, "HPG", walk(10.0, 11.0), opens={S[1]: 10.5})  # a gap up on t+1
    decide(market, "HPG")
    fill(market)
    return_20, _, _, hit10 = outcomes(market)[("HPG", "fake/model")]
    assert return_20 == pytest.approx(11.0 / 10.5 - 1)  # from the open of t+1
    assert hit10 is True  # from the close of t: +10%


def test_an_illiquid_symbol_is_not_in_the_universe(market: Engine) -> None:
    stock(market, "HPG", 10.0, 10.1)
    bars(market, "TINY", walk(10.0, 9.0), volume=10)  # -10%, far below MIN_TURNOVER, nobody decided it
    decide(market, "HPG")
    assert fill(market) == (1, 0, 0, 0)
    assert outcomes(market)[("HPG", "fake/model")][1] == 0.0  # alone in its universe: TINY is not below it


def test_a_decided_symbol_is_ranked_even_under_the_turnover(market: Engine) -> None:
    stock(market, "HPG", 10.0, 10.1)
    bars(market, "TINY", walk(10.0, 9.0), volume=10)  # the screen kept it; bars re-stored since put it under
    decide(market, "HPG")
    decide(market, "TINY")
    assert fill(market) == (2, 0, 0, 0)
    assert outcomes(market)[("HPG", "fake/model")][1] == 1.0  # above TINY


def test_a_bar_stored_late_refreshes_the_ranking_of_its_session(market: Engine) -> None:
    stock(market, "A", 10.0, 10.5)
    closes = walk(10.0, 10.1)
    late = closes.pop(S[5])  # B misses a bar: no outcome, so A is ranked alone
    bars(market, "B", closes)
    decide(market, "A")
    assert fill(market) == (1, 0, 0, 0)
    assert hits(market) == {"A": False}
    bars(market, "B", {S[5]: late})  # a backfill
    assert fill(market) == (0, 1, 0, 0)
    assert outcomes(market)[("A", "fake/model")][1:3] == (1.0, True)  # above B now


def test_a_bar_restored_beyond_the_band_clears_a_filled_outcome(market: Engine) -> None:
    stock(market, "HPG", 20.0, 21.0)
    decide(market, "HPG")
    assert fill(market) == (1, 0, 0, 0)
    with market.begin() as connection:  # one bar re-stored on another adjustment: a -15% move inside the window
        connection.execute(
            text("UPDATE vn_stock_prices SET close = close * 0.85 WHERE symbol = 'HPG' AND date = :d"), {"d": S[5]}
        )
    assert fill(market) == (0, 0, 1, 1)
    assert outcomes(market) == {("HPG", "fake/model"): (None, None, None, None)}
    assert fill(market) == (0, 0, 0, 1)  # cleared once, then only counted as empty


def test_a_decision_older_than_the_refresh_window_is_final(market: Engine) -> None:
    bars(market, "HPG", walk(20.0, 18.0) | {S[2]: 18.0})  # an ex-rights gap: empty for good
    decide(market, "HPG")
    assert fill(market) == (0, 0, 0, 1)
    after = [S[-1] + dt.timedelta(days=n) for n in range(1, 3 * REFRESH_SESSIONS)]
    later = [day for day in after if day.weekday() < 5][:REFRESH_SESSIONS]
    bars(market, "MARKET", dict.fromkeys(later, 10.0), volume=1)  # S[0] is no longer among the last 40 sessions
    assert fill(market) == (0, 0, 0, 0)  # neither tried nor counted


def test_a_decision_without_its_twentieth_session_waits(market: Engine) -> None:
    stock(market, "HPG", 20.0, 20.0, start=4)
    decide(market, "HPG", S[4])  # t+20 would be S[24], not stored yet
    assert fill(market) == (0, 0, 0, 0)  # not due: not counted as left empty
    assert outcomes(market) == {("HPG", "fake/model"): (None, None, None, None)}


def test_a_ceiling_close_is_kept(market: Engine) -> None:
    closes = walk(22.89, 22.89) | {S[0]: 20.0, S[1]: 21.4}  # +7% twice: HOSE's band, rounded down to the tick
    bars(market, "HPG", closes)
    decide(market, "HPG")
    assert fill(market) == (1, 0, 0, 0)


def test_an_ex_rights_gap_leaves_the_outcome_empty(market: Engine) -> None:
    bars(market, "HPG", walk(20.0, 18.0) | {S[2]: 18.0})  # -10% in one session: an adjustment, not a trade
    decide(market, "HPG")
    assert fill(market) == (0, 0, 0, 1)
    assert outcomes(market) == {("HPG", "fake/model"): (None, None, None, None)}


def test_a_move_before_the_session_decided_is_ignored(market: Engine) -> None:
    bars(market, "HPG", {S[0]: 10.0} | walk(20.0, 20.6, start=1))
    decide(market, "HPG", S[1])
    assert fill(market) == (1, 0, 0, 0)


def test_a_symbol_halted_on_its_twentieth_session_keeps_an_empty_outcome(market: Engine) -> None:
    closes = walk(20.0, 21.0, extra=1)
    del closes[S[END]]  # trades again on S[21]: its own twentieth bar would be a later session
    bars(market, "HPG", closes)
    decide(market, "HPG")
    assert fill(market) == (0, 0, 0, 1)


def test_a_missing_bar_in_between_leaves_the_outcome_empty(market: Engine) -> None:
    closes = walk(20.0, 21.0)
    del closes[S[5]]
    bars(market, "HPG", closes)
    decide(market, "HPG")
    assert fill(market) == (0, 0, 0, 1)


def test_a_session_missing_for_every_symbol_waits_until_it_is_stored(engine: Engine) -> None:
    calendar = dict.fromkeys(S, 20.0)
    del calendar[S[2]]  # the sync missed S[2]: the stored dates alone would make S[21] the twentieth session
    bars(engine, "MARKET", calendar, volume=1)
    closes = walk(20.0, 21.0, extra=1)
    del closes[S[2]]
    bars(engine, "HPG", closes | {S[END + 1]: 21.2})  # within MAX_MOVE: only the calendar check stops it
    decide(engine, "HPG")
    assert fill(engine) == (0, 0, 0, 1)
    bars(engine, "MARKET", {S[2]: 20.0}, volume=1)  # stored later (a backfill)
    bars(engine, "HPG", {S[2]: walk(20.0, 21.0)[S[2]]})
    assert fill(engine) == (1, 0, 0, 0)
    assert outcomes(engine)[("HPG", "fake/model")][0] == pytest.approx(0.05)  # t+20 is S[20], not S[21]


def test_a_session_stored_during_the_run_is_left_for_the_next_run(engine: Engine) -> None:
    calendar = dict.fromkeys(S[: END + 1], 20.0)
    del calendar[S[2]]  # missed by the sync; the newest stored session is S[20], the 19th after S[0]
    bars(engine, "MARKET", calendar, volume=1)
    bars(engine, "HPG", calendar)
    decide(engine, "HPG")
    stored = []

    def sync_commits_a_session(day: dt.date) -> bool:  # runs between the range query and the UPDATE
        if not stored:
            bars(engine, "MARKET", {S[END + 1]: 20.0}, volume=1)  # its own connection: committed, seen by the UPDATE
            bars(engine, "HPG", {S[END + 1]: 21.0})
            stored.append(S[END + 1])
        return day.weekday() < 5

    with engine.begin() as connection:
        # without the bound, S[21] would be the twentieth stored date after S[0], and the calendar, built up to S[20],
        # would count 20 working days in (S[0], S[21]]: the row would be filled from a 21-session window
        assert fill_outcomes(connection, sync_commits_a_session) == (0, 0, 0, 0)
    assert outcomes(engine) == {("HPG", "fake/model"): (None, None, None, None)}


def test_a_holiday_is_not_a_missing_session(engine: Engine) -> None:
    calendar = dict.fromkeys(S, 20.0)
    del calendar[S[2]]  # a day off: no bar for anyone
    bars(engine, "MARKET", calendar, volume=1)
    closes = dict(zip([day for day in S if day != S[2]], walk(20.0, 21.0).values(), strict=False))
    bars(engine, "HPG", closes)
    decide(engine, "HPG")
    assert fill(engine, days_off=(S[2],)) == (1, 0, 0, 0)
    assert outcomes(engine)[("HPG", "fake/model")][0] == pytest.approx(0.05)  # S[21] is the twentieth after S[0]


def test_every_model_of_a_symbol_gets_the_outcome(market: Engine) -> None:
    stock(market, "HPG", 20.0, 21.0)
    decide(market, "HPG", model="a/one")
    decide(market, "HPG", model="b/two")
    assert fill(market) == (2, 0, 0, 0)
    assert outcomes(market)[("HPG", "a/one")] == outcomes(market)[("HPG", "b/two")]


def test_a_second_run_changes_nothing(market: Engine) -> None:
    stock(market, "HPG", 20.0, 21.0)
    bars(market, "FPT", walk(50.0, 40.0) | {S[1]: 40.0})  # left empty for good
    decide(market, "HPG")
    decide(market, "FPT")
    assert fill(market) == (1, 0, 0, 1)
    table = outcomes(market)
    assert fill(market) == (0, 0, 0, 1)  # the filled row is not touched again; the empty one is due and still empty
    assert outcomes(market) == table


def test_a_row_answered_again_is_filled_again(market: Engine) -> None:
    stock(market, "HPG", 20.0, 21.0)
    decide(market, "HPG")
    fill(market)
    table = outcomes(market)
    with market.begin() as connection:  # what the deciders' upsert does to a symbol answered again
        connection.execute(
            text("UPDATE vn_stock_decisions SET hit = NULL, return_20 = NULL, percentile_20 = NULL, hit10_20 = NULL")
        )
    assert fill(market) == (1, 0, 0, 0)
    assert outcomes(market) == table


def test_no_decision_does_nothing(market: Engine) -> None:
    assert fill(market) == (0, 0, 0, 0)


def test_the_universe_labels_cover_every_symbol_of_a_decided_session(market: Engine) -> None:
    with market.connect() as connection:
        assert universe_labels(connection, lambda day: day.weekday() < 5) == {}  # nothing decided
    for n, symbol in enumerate("ABCDEF", start=1):  # +1% to +6%, F also reaches hit10_20
        stock(market, symbol, 10.0, 10.0 + n / 10 + (0.5 if symbol == "F" else 0))
    decide(market, "A")  # one decision is enough: the base rate is over the whole universe
    with market.connect() as connection:
        labels = universe_labels(connection, lambda day: day.weekday() < 5)
    assert {key: (known.hit, known.hit10_20) for key, known in labels.items()} == {
        (S[0], s): (s == "F", s == "F") for s in "ABCDEF"
    }
    assert labels[S[0], "F"].move_20 == pytest.approx(11.1 / 10 - 1)
