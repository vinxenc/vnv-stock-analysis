"""The day's messages (Phase 2 step 7): one overview of every candidate, then one buy call per symbol that at least one
decider answered buy for, with the deciders that answered buy and the strongest reasons, written by a language model
(docs/plans/daily-html-report.md, step 4). Plain text in Vietnamese, for any channel (`libs/channel`). Building them
needs no database and no network: the caller gives the answers and the provider."""

import datetime as dt
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from pydantic import field_validator

from libs.analysis.models import Model
from libs.analysis.summary import LEGEND, scored
from libs.decision.candidates import MIN_SCORE, Candidate
from libs.decision.llm import FIELDS
from libs.decision.models import Verdict
from libs.decision.outcome import HORIZON
from libs.llm import LLMError, LLMProvider
from libs.logger import Logger, LogxideLogger

WORKERS = 8  # buy-call texts written at once
# a bullet or a number the model put despite the prompt; a dash or a number only with a space or nothing after it, so
# 1.5 and -0.5 stay
MARKER = re.compile(r"^\s*(?:[•*·]\s*|[-–](?:\s+|$)|\d+[.)](?:\s+|$))")
REASONS = 3  # at most, strongest first
# The short name of a decider in the messages, by the start of its `model_name`; any other keeps its full name
SHORT = (
    ("anthropic/", "claude"),
    ("typesafe/jev", "jev"),
    ("sklearn/logistic", "logistic"),
    ("lightgbm/", "lightgbm"),
    ("tabicl/", "tabicl"),
    ("amazon/chronos", "chronos"),
    ("NX-AI/TiRex", "tirex"),
)
FOOTER = "Chỉ để tham khảo, không phải khuyến nghị đầu tư."
SETUP = {True: "setup ✓", False: "setup ✗", None: "setup ?"}  # Candidate.entry_setup; None: not known yet
SETUP_LEGEND = (
    "setup ✓ = MACD ngày vừa cắt lên (≤ 2 phiên) và MACD tuần thấp, đang quay lên; ✗ = không; ? = chưa đủ dữ liệu."
)

WRITER = f"""\
You write the reason part of one message in Vietnamese, for a Telegram channel, about one stock listed in Vietnam \
(HOSE) that at least one of the screening models answered "buy" for, held up to {HORIZON} sessions. The user message \
is one JSON object: the session date (`session`), the `candidate` with its screening score (0 to 100), its theme \
scores, its technical indicators with their raw values, its flags, its daily and weekly bars up to the session \
(adjusted prices, thousand VND), its entry setup and its recent scores, and `answers`: each model's decision, its \
probability of buy (0 to 1) and its reason when it gave one. The candidate's fields beyond the indicators:

{FIELDS}

Write `reasons`: the 2 or 3 strongest reasons in the data for the models' buy, strongest first, each one short \
sentence, plain text without Markdown, bullets or numbering (the symbol, the score and the models that answered buy \
are already printed above them). Name the data points behind each reason (indicators, price and volume of the last \
bars).

Use only the data given. Do not use or invent news, financials, events, other symbols, price targets or stop levels. \
An indicator whose status is `unavailable` has no value, nor has a null: never guess it."""

logger = LogxideLogger("decision_report")


class Answer(NamedTuple):
    """One decider's stored answer about one symbol."""

    decision: Verdict
    probability: float  # of buy
    reason: str | None


type Answers = dict[str, dict[str, Answer]]  # symbol -> model_name -> answer


class BuyCallText(Model):
    reasons: list[str]

    @field_validator("reasons")
    @classmethod
    def _not_blank(cls, value: list[str]) -> list[str]:
        """Blank reasons fit the JSON schema, but are none: no reason left fails here, so the stored reasons are used;
        past `REASONS` the weakest are dropped; a leading bullet or number goes (the message adds its own). A
        validator, not `Field(min_length=1)`: the JSON schema sent for structured output takes no bounds."""
        reasons = [MARKER.sub("", reason).strip() for reason in value]
        reasons = [reason for reason in reasons if reason]
        if not reasons:
            raise ValueError("no reason")
        return reasons[:REASONS]


def short(model_name: str) -> str:
    return next((name for start, name in SHORT if model_name.startswith(start)), model_name)


def buys(answers: dict[str, Answer]) -> int:
    return sum(answer.decision == Verdict.BUY for answer in answers.values())


def is_buy_call(answers: dict[str, Answer]) -> bool:
    """At least one decider answered buy (user, 2026-12-01); the message still shows every other decider's answer."""
    return buys(answers) > 0


def overview(session: dt.date, candidates: list[Candidate], answers: Answers, models: list[str]) -> str:
    """One line per candidate in the given order: its score, how many deciders answered buy and which ones, with their
    probability of buy; 🟢 marks a buy call, the score carries its band and the line the entry setup."""
    lines = [f"📊 Phiên {session}: {len(candidates)} mã điểm ≥ {MIN_SCORE}, {len(models)} decider", ""]
    for rank, candidate in enumerate(candidates, 1):
        mine = answers.get(candidate.symbol, {})
        mark = "🟢 " if is_buy_call(mine) else ""
        line = f"{rank}. {mark}{candidate.symbol} {scored(candidate.score)} · {SETUP[candidate.entry_setup]}"
        line += f" · mua {buys(mine)}/{len(models)}"
        if missing := len(models) - len(mine):
            line += f", thiếu {missing}"
        if buyers := [f"{short(m)} {a.probability:.2f}" for m, a in sorted(mine.items()) if a.decision == Verdict.BUY]:
            line += f" ({', '.join(buyers)})"
        lines.append(line)
    counts = dict.fromkeys(models, 0)
    for candidate in candidates:
        for model, answer in answers.get(candidate.symbol, {}).items():
            counts[model] += answer.decision == Verdict.BUY
    lines += ["", "Số mã mua theo decider: " + " · ".join(f"{short(model)} {n}" for model, n in counts.items())]
    lines += ["🟢 = có decider báo mua (con số: xác suất mua).", LEGEND, SETUP_LEGEND, FOOTER]
    return "\n".join(lines)


def buy_calls(
    session: dt.date,
    candidates: list[Candidate],
    answers: Answers,
    models: list[str],
    provider: LLMProvider,
    model: str,
    log: Logger = logger,
) -> list[str]:
    """One message per candidate that is a buy call, in the given order: the symbol, the session, the score line, the
    deciders that answered buy (highest probability first), then the strongest reasons as bullets. The header is built
    here, so its numbers never come from the model; the model writes the reasons. A model that gives none is logged and
    replaced by the reasons the deciders stored: a buy call is never dropped for it."""
    called = [c for c in candidates if is_buy_call(answers.get(c.symbol, {}))]

    def message(candidate: Candidate) -> str:
        mine = answers.get(candidate.symbol, {})
        bought = sorted(((a.probability, short(m)) for m, a in mine.items() if a.decision == Verdict.BUY), reverse=True)
        return "\n".join(
            [
                f"🟢 {candidate.symbol}",
                f"{session:%d/%m/%Y}",
                f"Điểm {scored(candidate.score)} · {SETUP[candidate.entry_setup]} · mua {buys(mine)}/{len(models)}",
                " · ".join(f"{name} {probability:.2f}" for probability, name in bought),
                *(f"• {line}" for line in reasons(candidate, mine)),
            ]
        )

    def reasons(candidate: Candidate, mine: dict[str, Answer]) -> list[str]:
        question = {
            "session": session.isoformat(),
            "candidate": candidate.model_dump(mode="json"),
            "answers": {name: answer._asdict() for name, answer in mine.items()},
        }
        try:
            return provider.complete(model, WRITER, json.dumps(question), BuyCallText).answer.reasons
        except LLMError as error:  # its message never quotes the answer or the symbol: the log is public
            log.warning("a buy call goes out with the stored reasons: %s", error)
            stored = [  # the reasons of the buys only: a skip's reason argues against the call
                f"{short(name)}: {answer.reason}"
                for name, answer in sorted(mine.items())
                if answer.reason and answer.decision == Verdict.BUY
            ]
            return stored or ["(Không có lý do: LLM lỗi.)"]

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(message, called))
