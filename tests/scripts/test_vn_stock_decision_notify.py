import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import Engine

import scripts.vn_stock_decision_notify as notify
from libs.channel import ChannelError
from libs.db import upsert
from libs.db.models import DecisionRecord
from libs.decision.candidates import build_input, write_input
from scripts.vn_stock_decision_notify import main
from tests.libs.channel.fakes import Fake
from tests.libs.decision.fakes import DAY, Writer, report, result, write_history


def write_candidates(tmp_path: Path, *scores: tuple[str, float]) -> Path:
    """The input JSON with these (symbol, score), in this order, none filtered out."""
    history = tmp_path / "history"
    history.mkdir(exist_ok=True)
    for code, _ in scores:
        write_history(history, code)
    path = tmp_path / "input.json"
    write_input(build_input(report(*(result(code, score) for code, score in scores)), history, min_score=0), path)
    return path


def store(engine: Engine, *rows: tuple[dt.date, str, str, str, float]) -> None:
    with engine.begin() as connection:
        upsert(
            connection,
            DecisionRecord,
            [
                {"date": day, "symbol": symbol, "model_name": model, "decider": "llm", "decision": decision}
                | {"probability": probability, "input": {}, "reason": f"lý do {model}"}
                for day, symbol, model, decision, probability in rows
            ],
        )


@pytest.fixture
def decided(tmp_path: Path, engine: Engine) -> Path:
    """HPG: 2 of 2 deciders buy; FPT: 1 of 2 (also a call); SSI: no answer; VCB is under 40."""
    store(
        engine,
        (DAY, "HPG", "b/model", "buy", 0.62),
        (DAY, "HPG", "a/model", "buy", 0.7),
        (DAY, "FPT", "a/model", "buy", 0.555),
        (DAY, "FPT", "b/model", "skip", 0.2),
        (DAY, "VCB", "a/model", "buy", 0.9),
        (DAY, "SSI", notify.RETIRED[0], "buy", 1.0),  # a retired decider: no vote, not a decider
        (DAY - dt.timedelta(days=1), "SSI", "c/model", "buy", 0.7),  # another session: not a decider of DAY
    )
    return write_candidates(tmp_path, ("FPT", 45), ("HPG", 71.5), ("VCB", 29.9), ("SSI", 40))


def test_sends_the_overview_then_each_buy_call_to_every_channel(decided: Path, engine: Engine) -> None:
    channels, writer = [Fake("a"), Fake("b")], Writer()
    assert main(decided, engine, channels, writer, "x/model") == 0
    for channel in channels:
        overview, call, fpt = channel.sent
        assert overview.splitlines()[2:5] == [
            "1. 🟢 HPG 🌲 71.5 · setup ? · mua 2/2 (a/model 0.70, b/model 0.62)",
            "2. 🟢 FPT 🟠 45.0 · setup ? · mua 1/2 (a/model 0.56)",
            "3. SSI 🟠 40.0 · setup ? · mua 0/2, thiếu 2",
        ]
        assert call.startswith("🟢 HPG\n10/11/2026\n")
        assert "• why HPG" in call
        assert "\na/model 0.56\n" in fpt
        assert channel.order == ["text", "file", "text", "text"]  # the page, between the overview and the buy calls
        ((name, content, caption),) = channel.files
        assert name == "vnv-2026-11-10.html" and content.startswith(b"<!DOCTYPE html>")
        assert caption == "📈 Điểm và số decider báo mua, 20 phiên đến 10/11/2026"
    assert len(writer.calls) == 2


def test_a_failing_channel_fails_the_job_after_the_others_got_everything(decided: Path, engine: Engine) -> None:
    good = Fake("good")
    assert main(decided, engine, [Fake("bad", fail=True), good], Writer(), "x/model") == 1
    assert len(good.sent) == 3 and len(good.files) == 1


def test_a_page_that_cannot_be_built_never_stops_the_messages(
    decided: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise ValueError("HPG")

    monkeypatch.setattr(notify, "grid", broken)
    channel, warnings = Fake("a"), []

    class Log:
        def info(self, msg: str, *args: object) -> None:
            pass

        def warning(self, msg: str, *args: object) -> None:
            warnings.append(msg % args)

    assert main(decided, engine, [channel], Writer(), "x/model", Log()) == 1
    assert channel.order == ["text", "text", "text"]  # the overview and both buy calls
    assert warnings == ["not delivered: page: ValueError"]  # the type only, never the message


def test_no_buy_call_asks_no_model(tmp_path: Path, engine: Engine) -> None:
    store(engine, (DAY, "FPT", "a/model", "skip", 0.3))
    channel, writer = Fake("a"), Writer()
    assert main(write_candidates(tmp_path, ("FPT", 45)), engine, [channel], writer, "x/model") == 0
    assert len(channel.sent) == 1
    assert writer.calls == []


def test_the_model_is_needed_also_without_a_buy_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "")
    channel = Fake("a")
    with pytest.raises(RuntimeError, match="LLM_MODEL"):
        main(write_candidates(tmp_path, ("VCB", 29.9)), channels=[channel], provider=Writer())
    assert channel.sent == []


def test_default_provider_and_model(decided: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    writer = Writer()
    monkeypatch.setattr(notify, "OpenRouter", lambda: writer)
    monkeypatch.setenv("LLM_MODEL", "env/model")
    assert main(decided, engine, [Fake("a")]) == 0
    assert writer.calls[0][0] == "env/model"


def test_no_candidate_sends_nothing(tmp_path: Path, engine: Engine) -> None:
    channel = Fake("a")
    assert main(write_candidates(tmp_path, ("VCB", 29.9)), engine, [channel], Writer(), "x/model") == 0
    assert channel.sent == []


def test_the_default_channel_needs_its_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    with pytest.raises(ChannelError, match="TELEGRAM_BOT_TOKEN"):
        main(write_candidates(tmp_path, ("VCB", 29.9)))  # also on a day without a candidate
