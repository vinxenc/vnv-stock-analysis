from pathlib import Path

import pytest
from pydantic import ValidationError

from libs.decision.candidates import Candidate, build_input
from libs.decision.models import Verdict
from libs.decision.report import WRITER, Answer, BuyCallText, buy_calls, is_buy_call, overview, short
from tests.libs.decision.fakes import DAY, Writer, report, result, write_history

BUY, SKIP = Verdict.BUY, Verdict.SKIP


def candidates(tmp_path: Path, *scores: tuple[str, float]) -> list[Candidate]:
    for code, _ in scores:
        write_history(tmp_path, code)
    return build_input(report(*(result(code, score) for code, score in scores)), tmp_path, min_score=0).symbols


MODELS = ["a/one", "b/two", "c/three", "d/four"]
ANSWERS = {
    "HPG": {
        "a/one": Answer(BUY, 0.62, "MACD cắt lên"),
        "b/two": Answer(BUY, 0.7, None),
        "c/three": Answer(BUY, 0.55, None),
        "d/four": Answer(SKIP, 0.2, None),
    },
    "FPT": {"a/one": Answer(BUY, 0.6, None), "b/two": Answer(BUY, 0.51, None), "c/three": Answer(SKIP, 0.1, None)},
    "SSI": {"a/one": Answer(BUY, 0.9, "đột biến khối lượng"), "b/two": Answer(BUY, 0.8, None)},
}


@pytest.mark.parametrize(
    ("model_name", "name"),
    [
        ("anthropic/claude-opus-5.5", "claude"),
        ("typesafe/jev-1.14", "jev"),
        ("sklearn/logistic-top20_20-44", "logistic"),
        ("lightgbm/top20_20-44", "lightgbm"),
        ("tabicl/v2-90-sessions-top20_20-44", "tabicl"),
        ("amazon/chronos-2-hit10_20", "chronos"),
        ("NX-AI/TiRex-2-hit10_20", "tirex"),
        ("x/new-model", "x/new-model"),  # unknown: its full name
    ],
)
def test_short_names(model_name: str, name: str) -> None:
    assert short(model_name) == name


def test_one_buy_is_a_buy_call() -> None:
    assert is_buy_call({"a/one": Answer(BUY, 0.51, None), "b/two": Answer(SKIP, 0.1, None)})
    assert not is_buy_call({"a/one": Answer(SKIP, 0.4, None)})
    assert not is_buy_call({})


def test_overview(tmp_path: Path) -> None:
    hpg, fpt, vcb = candidates(tmp_path, ("HPG", 71.5), ("FPT", 45), ("VCB", 40))
    listed = [hpg, fpt.model_copy(update={"entry_setup": True}), vcb.model_copy(update={"entry_setup": False})]
    assert overview(DAY, listed, ANSWERS, MODELS).splitlines() == [
        "📊 Phiên 2026-11-10: 3 mã điểm ≥ 30, 4 decider",
        "",
        "1. 🟢 HPG 🌲 71.5 · setup ? · mua 3/4 (a/one 0.62, b/two 0.70, c/three 0.55)",
        "2. 🟢 FPT 🟠 45.0 · setup ✓ · mua 2/4, thiếu 1 (a/one 0.60, b/two 0.51)",
        "3. VCB 🟠 40.0 · setup ✗ · mua 0/4, thiếu 4",
        "",
        "Số mã mua theo decider: a/one 2 · b/two 2 · c/three 1 · d/four 0",
        "🟢 = có decider báo mua (con số: xác suất mua).",
        "Màu điểm: 🟣 ≥80 · 🌲 70–80 · 🟩 60–70 · 🟡 50–60 · 🟠 40–50 · 🟤 30–40 · 🔴 20–30 · 🔵 <20",
        "setup ✓ = MACD ngày vừa cắt lên (≤ 2 phiên) và MACD tuần thấp, đang quay lên; ✗ = không; ? = chưa đủ dữ liệu.",
        "Chỉ để tham khảo, không phải khuyến nghị đầu tư.",
    ]


def test_one_buy_call_per_symbol_with_the_written_reason(tmp_path: Path) -> None:
    listed = candidates(tmp_path, ("HPG", 71.5), ("VCB", 50), ("FPT", 45), ("SSI", 42))  # VCB: no answer, no call
    writer = Writer()
    texts = buy_calls(DAY, listed, ANSWERS, MODELS[:3], writer, "x/model")
    assert texts[0].splitlines() == [
        "🟢 HPG",
        "10/11/2026",
        "Điểm 🌲 71.5 · setup ? · mua 3/3",
        "b/two 0.70 · a/one 0.62 · c/three 0.55",  # the buyers only, highest probability first
        "• why HPG",
        "• also HPG",
    ]
    assert [text.splitlines()[0] for text in texts] == ["🟢 HPG", "🟢 FPT", "🟢 SSI"]
    assert "mua 2/3\na/one 0.60 · b/two 0.51\n" in texts[1]  # a skip is not listed
    model, system, question, schema = next(call for call in writer.calls if call[2]["candidate"]["symbol"] == "SSI")
    assert (model, system, schema) == ("x/model", WRITER, BuyCallText)
    assert question["session"] == "2026-11-10"
    assert question["candidate"]["bars"]
    assert question["answers"] == {
        "a/one": {"decision": "buy", "probability": 0.9, "reason": "đột biến khối lượng"},
        "b/two": {"decision": "buy", "probability": 0.8, "reason": None},
    }


def test_a_reason_the_model_cannot_write_falls_back_to_the_stored_ones(tmp_path: Path) -> None:
    listed = candidates(tmp_path, ("HPG", 71.5), ("SSI", 42))
    warnings: list[str] = []

    class Log:
        def warning(self, msg: str, *args: object) -> None:
            warnings.append(msg % args)

    texts = buy_calls(DAY, listed, ANSWERS, MODELS[:2], Writer(fail={"HPG", "SSI"}), "x/model", Log())
    assert texts[0].endswith("\n• a/one: MACD cắt lên")
    assert len(warnings) == 2
    assert "HPG" not in warnings[0]
    stored = {"HPG": {name: answer._replace(reason=None) for name, answer in ANSWERS["HPG"].items()}}
    stored["HPG"]["d/four"] = Answer(SKIP, 0.2, "giá dưới MA200")  # a skip's reason is never a buy-call bullet
    (text,) = buy_calls(DAY, listed[:1], stored, MODELS, Writer(fail={"HPG"}), "x/model", Log())
    assert text.endswith("\n• (Không có lý do: LLM lỗi.)")
    assert "MA200" not in text


def test_a_blank_text_is_no_answer() -> None:
    """OpenRouter turns the validation error into an LLMError, so the stored reasons are used instead."""
    with pytest.raises(ValidationError):
        BuyCallText.model_validate_json('{"reasons": [" \\n ", ""]}')
    with pytest.raises(ValidationError):
        BuyCallText.model_validate_json('{"reasons": []}')
    answer = BuyCallText.model_validate_json('{"reasons": [" MACD cắt lên. ", "", "a", "b", "c"]}')
    assert answer.reasons == ["MACD cắt lên.", "a", "b"]  # blanks dropped, at most 3
    marked = BuyCallText.model_validate_json('{"reasons": ["• a", "- b", "2. c", "5 phiên tăng"]}')
    assert marked.reasons == ["a", "b", "c"]  # the model's own bullets and numbers go
    kept = BuyCallText.model_validate_json('{"reasons": ["5 phiên tăng", "1.5 lần khối lượng", "-0.5% ngày qua"]}')
    assert kept.reasons == ["5 phiên tăng", "1.5 lần khối lượng", "-0.5% ngày qua"]  # numbers, not markers
    with pytest.raises(ValidationError):
        BuyCallText.model_validate_json('{"reasons": ["• ", "1. ", "- ", "-", "1."]}')  # markers alone
