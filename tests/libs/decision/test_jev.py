import json
from pathlib import Path

import pytest

from libs.decision.jev import MODEL, QUESTION_VERSION, QUESTIONS, JevDecider
from libs.decision.llm import FIELDS, QUESTION
from libs.decision.models import Decider, Verdict
from libs.llm import LLMError
from tests.libs.decision.fakes import DAY
from tests.libs.decision.test_llm import Messages, candidates


def choice(winner: str = "buy", buy: float = 0.61) -> dict:
    return {"type": "choice", "choice": winner, "probabilities": {"buy": buy, "skip": 1 - buy}, "confidence": 0.7}


def body(answer: object) -> dict:
    return {
        "id": "gen-dec-1",
        "model": f"{MODEL}-20261014",
        "provider": "TypeSafe",
        "answers": {"target": answer},
        "usage": {"input_tokens": 900, "output_tokens": 0, "cost": 0.0001},
    }


class FakeOpenRouter:
    """Answers every `decide` call with `response`, keeping the calls."""

    name = "openrouter"

    def __init__(self, response: dict) -> None:
        self.response = response
        self.calls: list[tuple[str, dict, dict]] = []

    def decide(self, model: str, state: object, questions: dict) -> dict:
        self.calls.append((model, state, questions))
        return self.response


def test_one_decision_per_candidate_from_the_probability_of_buy(tmp_path: Path) -> None:
    provider = FakeOpenRouter(body(choice()))
    log = Messages()
    decider = JevDecider(provider, log=log)
    decisions = decider.decide_all(DAY, candidates(tmp_path, "HPG"))
    assert (decider.kind, decider.model_name) == (Decider.DECISION_MODEL, MODEL)
    hpg = decisions["HPG"]
    assert (hpg.decision, hpg.probability, hpg.reason) == (Verdict.BUY, 0.61, None)  # Jev gives no reason
    assert {key: hpg.input[key] for key in ("prompt_version", "provider", "answered_by", "session")} == {
        "prompt_version": QUESTION_VERSION,
        "provider": "openrouter",
        "answered_by": f"{MODEL}-20261014",
        "session": DAY.isoformat(),
    }
    model, state, questions = provider.calls[0]
    assert (model, questions) == (MODEL, QUESTIONS)
    assert state == {"session": DAY.isoformat(), "candidate": hpg.input["candidate"]}  # the LLM decider's JSON
    assert json.dumps(state)  # sent as JSON
    assert set(QUESTIONS["target"]["criteria"]) == {"buy", "skip"}
    assert log == [f"{MODEL} through openrouter: 1 of 1 calls answered, 900 input tokens, 0 output tokens"]


@pytest.mark.parametrize(("buy", "decision"), [(0.2, Verdict.SKIP), (0.4, Verdict.BUY)])
def test_the_code_decides_from_the_probability_of_buy(tmp_path: Path, buy: float, decision: Verdict) -> None:
    answer = choice("skip", buy)  # Jev's own choice is skip either way: kept in `input`, not stored as the decision
    hpg = JevDecider(FakeOpenRouter(body(answer))).decide_all(DAY, candidates(tmp_path, "HPG"))["HPG"]
    assert (hpg.decision, hpg.probability, hpg.input["model_decision"]) == (decision, buy, Verdict.SKIP)


def test_no_usage_keeps_the_answer(tmp_path: Path) -> None:
    response = body(choice()) | {"usage": None}
    assert JevDecider(FakeOpenRouter(response)).decide_all(DAY, candidates(tmp_path, "HPG"))["HPG"].probability == 0.61


@pytest.mark.parametrize(
    "answer",
    [
        {"type": "refusal"},
        {"type": "noul", "noul": 0.6},
        {"type": "choice", "choice": "hold", "probabilities": {"buy": 0.5, "skip": 0.5}},
        {"type": "choice", "choice": "buy", "probabilities": {"skip": 0.4}},  # no probability of buy
        {"type": "choice", "choice": "buy", "probabilities": {"buy": 1.3, "skip": -0.3}},
        ["SECRET"],
    ],
)
def test_an_unusable_answer_fails_without_quoting_it(tmp_path: Path, answer: object) -> None:
    with pytest.raises(LLMError, match="no usable answer from typesafe/jev-1.14") as error:
        JevDecider(FakeOpenRouter(body(answer))).decide_all(DAY, candidates(tmp_path, "HPG"))
    assert "SECRET" not in str(error.value)
    assert error.value.__suppress_context__


def test_no_answers_at_all_fails(tmp_path: Path) -> None:
    with pytest.raises(LLMError, match="no usable answer"):
        JevDecider(FakeOpenRouter({"model": MODEL})).decide_all(DAY, candidates(tmp_path, "HPG"))


def test_the_question_is_the_llms() -> None:
    """The same event and fields as the LLM's prompt, so both probabilities of buy mean the same thing."""
    assert QUESTION_VERSION == 2
    instructions = QUESTIONS["target"]["instructions"]
    assert QUESTION in instructions and FIELDS in instructions
    buy = QUESTIONS["target"]["criteria"]["buy"]
    assert "top 20%" in buy and "20 sessions" in buy
