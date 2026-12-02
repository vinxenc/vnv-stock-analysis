"""The LLM decider (Phase 2): one model, reached through any `LLMProvider`, answers buy or skip for each candidate
with the probability of buy and a short reason. One call per symbol, the answer validated against `Answer`."""

import datetime as dt
import json
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait

from pydantic import field_validator

from libs.analysis.models import Model
from libs.decision.base import BUY_THRESHOLD, BaseDecider, Decision, verdict
from libs.decision.candidates import (
    BARS,
    CROSS_SESSIONS,
    MIN_SCORES,
    SCORE_SESSIONS,
    TREND_SLOPE,
    VOLUME_WEEKS,
    Candidate,
)
from libs.decision.models import Decider, Verdict
from libs.decision.outcome import BIG_MOVE, HORIZON, TOP_SHARE
from libs.llm import Completion, LLMProvider
from libs.logger import Logger, LogxideLogger

PROMPT_VERSION = 4  # stored with every answer: bump it whenever SYSTEM or the user message changes (2: #12's raw;
# 3: the code buys at BUY_THRESHOLD, the reason explains the probability; 4: Phase 6, `top20_20`, weekly bars, entry
# setup, score history)
WORKERS = 8  # calls in flight at once: a day with many candidates must stay far from the job's timeout

# What both API deciders are told about the question and the new fields (Phase 6 step 3), so their probabilities mean
# the same thing. The numbers come from the code that computes them.
QUESTION = f"""\
Question: bought at the open of the market session after `session` and sold at the close {HORIZON} market sessions \
after `session`, will this stock's return be in the top {TOP_SHARE:.0%} of the session's liquid universe (every \
symbol the screen kept on `session`), or at least +{BIG_MOVE:.0%}? About one stock in five meets it, in a rising \
market as in a falling one."""

FIELDS = f"""\
- `bars`: the last {BARS} daily bars; `weekly_bars`: the last whole weeks (Monday to Friday, the market's sessions of \
each), each dated by its last session.
- `setup`: the entry setup's values. `macd_minus_signal`: the daily MACD (12, 26, 9) minus its signal line, as a \
fraction of the close. `sessions_since_macd_cross`: sessions since the daily MACD last crossed above its signal (0 = \
on `session`), null when it did not in the bars. `w_macd`, `w_macd_hist`: the weekly MACD line and histogram, as a \
fraction of the last weekly close; `w_macd_hist_change`: the histogram minus the week before's, same unit. `w_rsi14`: \
the weekly RSI 14. `w_close_location`: where the last week closed in its range (0 = its low, 1 = its high). \
`w_volume_ratio`: the last week's volume over the average of the {VOLUME_WEEKS} weeks before.
- `entry_setup`: true when the daily MACD crossed above its signal recently (`sessions_since_macd_cross` at most \
{CROSS_SESSIONS}) and is still above it, while the weekly MACD line is below 0 and its histogram is at most 0 but \
higher than the week before (a low weekly MACD turning up): an early entry, with room for a stop. Null when a MACD \
value it needs is not known yet (a short history).
- `scores`: the screening score on each of the last {SCORE_SESSIONS} sessions, oldest first, the last on `session` \
(the `score` above); the older ones are recomputed on today's adjusted prices; null where the symbol was outside that \
session's universe. `score_trend`: `change_5` (the score on `session` minus \
the score 5 sessions before), `change_20` (minus the first of the {SCORE_SESSIONS}), `slope_20` (the slope of a \
straight line through the known scores, points per session) and `trend`: `rising` from a slope of {TREND_SLOPE}, \
`falling` from -{TREND_SLOPE}, otherwise `flat`; null with fewer than {MIN_SCORES} known scores."""

PREFER = """\
Other things equal, prefer a symbol whose `entry_setup` is true, and a symbol whose score keeps rising: both make it \
more promising. Neither is required."""

SYSTEM = f"""\
You judge one stock listed in Vietnam (HOSE) for a {HORIZON}-session screen. The user message is one JSON object: the \
session date (`session`) and one `candidate` with its screening score (0 to 100), its theme scores, its technical \
indicators with their raw values, its flags, its daily and weekly bars up to the session (adjusted prices, thousand \
VND), its entry setup and its recent scores.

{QUESTION}

{FIELDS}

{PREFER}

Answer with:
- probability: your probability, from 0 to 1, that the answer is yes. Give the number you believe, not a confident \
one.
- decision: "buy" if you judge the symbol worth buying for that target, otherwise "skip". It is kept for reference \
only: the symbol is bought when your probability is at least {BUY_THRESHOLD}, whatever this field says.
- reason: two or three sentences in Vietnamese naming the data points behind your probability (not behind the \
decision field), so they still hold when the probability alone makes it a buy.

Judge only from the data given. Do not use or invent news, financials, events or other symbols. An indicator whose \
status is `unavailable` has no value, nor has a null: say so if it matters, never guess it."""

logger = LogxideLogger("llm_decider")


class Probability(Model):
    """Buy or skip with the probability of buy: what every API decider answers."""

    decision: Verdict
    probability: float

    @field_validator("probability")
    @classmethod
    def _between_0_and_1(cls, value: float) -> float:
        """A validator, not `Field(ge=0, le=1)`: the JSON schema sent for structured output takes no numeric bounds."""
        if not 0 <= value <= 1:
            raise ValueError("not between 0 and 1")
        return value


class Answer(Probability):
    reason: str


class LlmDecider(BaseDecider):
    kind = Decider.LLM
    prompt_version = PROMPT_VERSION

    def __init__(self, provider: LLMProvider, model: str, log: Logger = logger) -> None:
        """`model` is the id as the provider names it (`anthropic/claude-opus-5.5` on OpenRouter). It is also the
        `model_name` of the rows, without a provider prefix: the provider is in `input`."""
        self.provider = provider
        self.model_name = model
        self.log = log

    def decide_all(self, session: dt.date, candidates: list[Candidate]) -> dict[str, Decision]:
        """All or nothing: the first failure is raised once the calls in flight have ended; the calls not started
        yet are cancelled, so they are not paid for. The token totals of the calls that answered are logged either
        way."""
        pool = ThreadPoolExecutor(max_workers=WORKERS)
        futures = [pool.submit(self._ask, session, candidate) for candidate in candidates]
        wait(futures, return_when=FIRST_EXCEPTION)
        pool.shutdown(cancel_futures=True)  # waits for the calls in flight
        answered = [future.result() for future in futures if not future.cancelled() and not future.exception()]
        self.log.info(
            "%s through %s: %d of %d calls answered, %d input tokens, %d output tokens",
            self.model_name,
            self.provider.name,
            len(answered),
            len(candidates),
            sum(completion.input_tokens for _, completion in answered),
            sum(completion.output_tokens for _, completion in answered),
        )
        for future in futures:
            if not future.cancelled():
                future.result()  # raises the first failure, in the candidates' order
        return {
            candidate.symbol: Decision(
                **completion.answer.model_dump(exclude={"decision"}),
                decision=verdict(completion.answer.probability),  # the code decides; the model's own choice is kept
                input={
                    "prompt_version": self.prompt_version,
                    "provider": self.provider.name,
                    "answered_by": completion.model,
                    "model_decision": completion.answer.decision,
                    **question,
                },
            )
            for candidate, (question, completion) in zip(candidates, answered, strict=True)
        }

    def _ask(self, session: dt.date, candidate: Candidate) -> tuple[dict, Completion[Answer]]:
        """The question sent about one candidate and its answer."""
        question = {"session": session.isoformat(), "candidate": candidate.model_dump(mode="json")}
        return question, self.provider.complete(self.model_name, SYSTEM, json.dumps(question), Answer)
