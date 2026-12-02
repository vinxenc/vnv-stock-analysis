"""The decision-model decider (Phase 2 step 4): TypeSafe's Jev, through OpenRouter's Decisions API, answers one typed
question about each candidate, buy or skip, with the probability of each. Jev gives no reason.

The state is the same JSON the LLM decider reads (the session and one candidate); the question is the LLM's own text
(`top20_20`, Phase 6), so the probability of buy means the same thing for both."""

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ValidationError

from libs.decision.candidates import Candidate
from libs.decision.llm import FIELDS, PREFER, QUESTION, LlmDecider, Probability
from libs.decision.models import Decider, Verdict
from libs.decision.outcome import BIG_MOVE, HORIZON, TOP_SHARE
from libs.llm import Completion, LLMError, OpenRouter
from libs.logger import Logger, LogxideLogger

MODEL = "typesafe/jev-1.14"  # pinned, so `model_name` says what answered; the dated id that answered is in `input`
QUESTION_VERSION = 2  # stored with every answer: bump it whenever QUESTIONS or the state changes (2: Phase 6,
# `top20_20`, weekly bars, entry setup, score history)
QUESTIONS = {
    "target": {
        "type": "choice",
        "instructions": (
            "The state is one stock listed in Vietnam (HOSE) on the session `session`: its screening score (0 to 100),"
            " its theme scores, its technical indicators with their raw values, its flags, its daily and weekly bars"
            " up to the session (adjusted prices, thousand VND), its entry setup and its recent scores.\n\n"
            f"{QUESTION}\n\n{FIELDS}\n\n{PREFER}\n\n"
            "Judge only from the state; an indicator whose status is `unavailable` has no value, nor has a null."
        ),
        "criteria": {
            "buy": (
                f"Yes: from the open after the session to the close {HORIZON} sessions after it, the return is in the"
                f" top {TOP_SHARE:.0%} of the session's universe, or at least +{BIG_MOVE:.0%}."
            ),
            "skip": f"No: that return is below the top {TOP_SHARE:.0%} of the universe and below +{BIG_MOVE:.0%}.",
        },
    }
}

logger = LogxideLogger("jev_decider")


class Choice(BaseModel):
    """Jev's answer to a `choice` question. Not `Model`: the keys not read here (`confidence`, any later key of an
    alpha API) are ignored, not refused. A refusal is `{"type": "refusal"}` and fails `type`."""

    type: Literal["choice"]
    choice: Verdict
    probabilities: dict[Verdict, float]


class JevDecider(LlmDecider):
    """`LlmDecider`'s loop (parallel calls, all or nothing, token totals logged) with Jev's question in `_ask`."""

    kind = Decider.DECISION_MODEL
    prompt_version = QUESTION_VERSION

    def __init__(self, provider: OpenRouter, model: str = MODEL, log: Logger = logger) -> None:
        super().__init__(provider, model, log)

    def _ask(self, session: dt.date, candidate: Candidate) -> tuple[dict, Completion[Probability]]:
        state = {"session": session.isoformat(), "candidate": candidate.model_dump(mode="json")}
        body = self.provider.decide(self.model_name, state, QUESTIONS)
        try:
            answer = Choice.model_validate(body["answers"]["target"])
            probability = Probability(decision=answer.choice, probability=answer.probabilities[Verdict.BUY])
        except (LookupError, TypeError, ValidationError):
            # never the answer itself: the job log is public
            raise LLMError(f"no usable answer from {self.model_name}: a refusal or an unexpected shape") from None
        usage = body.get("usage")
        usage = usage if isinstance(usage, dict) else {}  # token counts are for the log: never worth a paid answer
        return state, Completion(
            probability, body.get("model", self.model_name), usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        )
