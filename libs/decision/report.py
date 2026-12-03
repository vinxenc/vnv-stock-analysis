"""The day's messages (Phase 2 step 7): one overview of every candidate, then one buy call per symbol that at least one
decider answered buy for, with every decider's answer and a reason written by a language model. Plain text in
Vietnamese, for any channel (`libs/channel`). Building them needs no database and no network: the caller gives the
answers and the provider."""

import datetime as dt
import json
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
VERDICT = {Verdict.BUY: "mua", Verdict.SKIP: "bỏ"}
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

Write `text`: 3 to 6 sentences, plain text without Markdown or headings (the symbol, the score and every model's \
answer are already printed above your text). Say why the models that answered buy favour the symbol, naming the data \
points that support it (indicators, price and volume of the last bars), then the main risk visible in the same data, \
with what the models that answered skip may see.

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
    text: str

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        """A blank text fits the JSON schema, but is no reason: it fails here, so the stored reasons are used. A
        validator, not `Field(min_length=1)`: the JSON schema sent for structured output takes no bounds."""
        if not value.strip():
            raise ValueError("blank")
        return value.strip()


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
        if buyers := [f"{model} {a.probability:.2f}" for model, a in sorted(mine.items()) if a.decision == Verdict.BUY]:
            line += f" ({', '.join(buyers)})"
        lines.append(line)
    counts = dict.fromkeys(models, 0)
    for candidate in candidates:
        for model, answer in answers.get(candidate.symbol, {}).items():
            counts[model] += answer.decision == Verdict.BUY
    lines += ["", "Số mã mua theo decider: " + " · ".join(f"{model} {n}" for model, n in counts.items())]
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
    """One message per candidate that is a buy call, in the given order. The header (votes, every decider's answer) is
    built here, so its numbers never come from the model; the model writes the reason. A model that gives no text is
    logged and replaced by the reasons the deciders stored: a buy call is never dropped for it."""
    called = [c for c in candidates if is_buy_call(answers.get(c.symbol, {}))]

    def message(candidate: Candidate) -> str:
        mine = answers.get(candidate.symbol, {})
        lines = [f"🟢 MUA {candidate.symbol} · phiên {session}"]
        votes = f"{buys(mine)}/{len(models)} decider báo mua"
        lines.append(f"Điểm {scored(candidate.score)} · {SETUP[candidate.entry_setup]} · {votes}")
        for name in models:
            answer = mine.get(name)
            lines.append(f"{name}: {VERDICT[answer.decision]} {answer.probability:.2f}" if answer else f"{name}: —")
        return "\n".join([*lines, "", reason(candidate, mine), "", FOOTER])

    def reason(candidate: Candidate, mine: dict[str, Answer]) -> str:
        question = {
            "session": session.isoformat(),
            "candidate": candidate.model_dump(mode="json"),
            "answers": {name: answer._asdict() for name, answer in mine.items()},
        }
        try:
            return provider.complete(model, WRITER, json.dumps(question), BuyCallText).answer.text
        except LLMError as error:  # its message never quotes the answer or the symbol: the log is public
            log.warning("a buy call goes out with the stored reasons: %s", error)
            stored = [f"{name}: {answer.reason}" for name, answer in sorted(mine.items()) if answer.reason]
            return "\n".join(["Lý do các decider đã lưu:", *stored]) if stored else "(Không có lý do: LLM lỗi.)"

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(message, called))
