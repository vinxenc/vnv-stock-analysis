"""Send the day's decisions to the channels (Phase 2 step 7): one overview, then one buy call per symbol.

Usage: uv run python -m scripts.vn_stock_decision_notify [input_json] [--console]
Default: out/vn_stock_decision_input.json (what `vn_stock_decision_filter` wrote). Needs $DATABASE_URL, the channel's
secrets ($TELEGRAM_BOT_TOKEN, $TELEGRAM_CHAT_ID), $OPENROUTER_API_KEY and $LLM_MODEL (the model that writes the buy
calls' reasons, the same as the LLM decider's), all read before anything else. `--console` prints the messages instead
of sending them, and writes the file under `out/`: a local preview, never in the workflow (its log is public).
The candidates are the symbols scored `MIN_SCORE` or more, highest score first; the deciders are every `model_name` with
a row in `vn_stock_decisions` for the session, less the RETIRED ones. The overview (`libs/decision/report.py`) goes out
first, then the HTML report of the last sessions as a file (`libs/decision/page.py`; one that cannot be built is a
failure of its own, the messages still go out), then one message per buy call
(at least one decider answered buy; the message shows the deciders that answered buy), in score order. No
candidate: nothing is sent.
A channel that fails does not stop the others, nor the later messages; the job fails at the end. A buy call whose
reason the model could not write goes out with the deciders' stored reasons (a warning).
Exit 0 = everything delivered (or no candidate), 1 = a channel failed, anything else = crash.
"""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import Engine, select

from libs.channel import Channel, Console, Telegram, send_all, send_file_all
from libs.db import connect
from libs.db.models import DecisionRecord
from libs.decision.candidates import MIN_SCORE, read_input
from libs.decision.history import RETIRED, SESSIONS, grid
from libs.decision.page import render
from libs.decision.report import Answer, Answers, buy_calls, is_buy_call, overview
from libs.llm import LLMProvider, OpenRouter
from libs.logger import Logger, LogxideLogger, job_summary

logger = LogxideLogger("vn_stock_decision_notify")


def main(
    input_json: Path = Path("out/vn_stock_decision_input.json"),
    engine: Engine | None = None,
    channels: list[Channel] | None = None,
    provider: LLMProvider | None = None,
    model: str | None = None,
    log: Logger = logger,
) -> int:
    """Send the overview and the buy calls of the input's session. Returns the exit code."""
    # every secret is read first, also on a day without a candidate or a buy call: a missing one fails on day one,
    # not on the first buy call, after the overview went out
    channels = [Telegram()] if channels is None else channels
    provider = provider or OpenRouter()
    model = model or os.environ.get("LLM_MODEL")  # an unset GitHub variable arrives as an empty string
    if not model:
        raise RuntimeError("$LLM_MODEL is not set: the model id as the provider names it")
    data = read_input(input_json)
    candidates = sorted((c for c in data.symbols if (c.score or 0) >= MIN_SCORE), key=lambda c: -c.score)
    if not candidates:
        log.info("%s", f"no candidate on {data.session}: nothing sent")
        return 0
    query = select(
        DecisionRecord.symbol,
        DecisionRecord.model_name,
        DecisionRecord.decision,
        DecisionRecord.probability,
        DecisionRecord.reason,
    ).where(DecisionRecord.date == data.session, DecisionRecord.model_name.not_in(RETIRED))
    answers: Answers = {}
    engine = engine or connect()
    with engine.connect() as connection:
        for symbol, name, decision, probability, reason in connection.execute(query):
            answers.setdefault(symbol, {})[name] = Answer(decision, probability, reason)
    models = sorted({name for mine in answers.values() for name in mine})
    failures = send_all(channels, overview(data.session, candidates, answers, models))
    try:  # after the overview, and never in the way of the buy calls
        with engine.connect() as connection:
            page = render(grid(connection, data.session)).encode()
        caption = f"📈 Điểm và số decider báo mua, {SESSIONS} phiên đến {data.session:%d/%m/%Y}"
        failures += send_file_all(channels, f"vnv-{data.session}.html", page, caption)
    except Exception as error:  # its message may quote symbols (SQL parameters): the log is public, the type only
        failures.append(f"page: {type(error).__name__}")
    called = sum(is_buy_call(answers.get(c.symbol, {})) for c in candidates)
    for text in buy_calls(data.session, candidates, answers, models, provider, model) if called else []:
        failures += send_all(channels, text)
    # counts only: which symbols are calls is the channel's content, and the job log is public
    line = f"notify of {data.session}: {len(candidates)} candidates, {len(models)} deciders, a page, {called} buy calls"
    line += f", to {', '.join(channel.name for channel in channels)}"
    job_summary(line + "\n")
    log.info("%s", line)
    for failure in failures:
        log.warning("not delivered: %s", failure)
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input_json", nargs="?", type=Path, default=Path("out/vn_stock_decision_input.json"))
    parser.add_argument("--console", action="store_true", help="print the messages instead of sending them")
    args = parser.parse_args()
    sys.exit(main(args.input_json, channels=[Console()] if args.console else None))
