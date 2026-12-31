import csv
import gzip
import json
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from libs.analysis.models import Timeframe
from libs.db import connect
from libs.db.models import Price


def test_migrations_roundtrip_and_match_the_models(alembic_config: Config) -> None:
    """upgrade head, downgrade to nothing, upgrade head again, then no drift between the models and the migrations."""
    command.downgrade(alembic_config, "base")
    engine = connect()
    assert inspect(engine).get_table_names() == ["alembic_version"]
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)
    assert set(inspect(engine).get_table_names()) == {
        "alembic_version",
        "vn_stock_prices",
        "vn_stock_screen_history",
        "vn_stock_rankings",
        "vn_stock_decisions",
        "vn_stock_price_sync_history",
    }
    assert {index["name"] for index in inspect(engine).get_indexes("vn_stock_prices")} == {"ix_vn_stock_prices_date"}
    # `alembic check` does not compare enum values: a new Timeframe member needs its own `ALTER TYPE` migration
    with engine.connect() as connection:
        assert connection.execute(text("SELECT enum_range(NULL::timeframe)::text[]")).scalar() == list(Timeframe)
    engine.dispose()


def test_seed_2026_11_09_holds_valid_bars_of_that_day_only() -> None:
    """The seed migration is skipped in the unit tests, so check its frozen file here."""
    with gzip.open("data/seeds/prices_2026_11_09.json.gz", "rt", encoding="utf-8") as file:
        prices = [Price.model_validate(row) for row in json.load(file)]
    listed = {row["code"] for row in csv.DictReader(Path("data/hose_symbols.csv").open(encoding="utf-8"))}
    assert {price.date.isoformat() for price in prices} == {"2026-11-09"}
    assert len({price.symbol for price in prices}) == len(prices)  # one bar per symbol
    assert {price.symbol for price in prices} <= listed


def test_seed_hnx_holds_valid_bars_of_the_added_symbols_only() -> None:
    """The symbols added on 2026-12-28 (HNX merged into HOSE) and those of the first seed make up the whole list."""
    with gzip.open("data/seeds/prices_hnx_2024_2026.json.gz", "rt", encoding="utf-8") as file:
        prices = [Price.model_validate(row) for row in json.load(file)]
    with gzip.open("data/seeds/prices_2025_2026.json.gz", "rt", encoding="utf-8") as file:
        seeded = {row["symbol"] for row in json.load(file)}
    listed = {row["code"] for row in csv.DictReader(Path("data/hose_symbols.csv").open(encoding="utf-8"))}
    dates = [price.date.isoformat() for price in prices]
    assert (min(dates), max(dates)) == ("2024-01-02", "2026-12-28")
    assert len({(price.symbol, price.date) for price in prices}) == len(prices)
    assert {price.symbol for price in prices} == listed - seeded


def test_seed_missed_hnx_sessions_holds_the_three_sessions_and_the_ex_rights_histories() -> None:
    """Every symbol of the HNX seed has the three missed sessions; only the ex-rights ones have older bars."""
    with gzip.open("data/seeds/prices_hnx_2026_12_31.json.gz", "rt", encoding="utf-8") as file:
        prices = [Price.model_validate(row) for row in json.load(file)]
    with gzip.open("data/seeds/prices_hnx_2024_2026.json.gz", "rt", encoding="utf-8") as file:
        seeded = [Price.model_validate(row) for row in json.load(file)]
    ex_rights = {"DSH", "HTC", "KSV", "MVB", "NTP", "QHD", "SEB"}
    keys = {(price.symbol, price.date.isoformat()) for price in prices}
    missed = {(symbol, day) for symbol, day in keys if day > "2026-12-28"}
    assert len(keys) == len(prices)
    assert missed == {(price.symbol, day) for price in seeded for day in ("2026-12-29", "2026-12-30", "2026-12-31")}
    # every bar of 0013 of those symbols is replaced: one left behind would keep its unadjusted price
    assert keys - missed == {(price.symbol, price.date.isoformat()) for price in seeded if price.symbol in ex_rights}
