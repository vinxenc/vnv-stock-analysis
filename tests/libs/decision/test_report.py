from pathlib import Path

import pytest
from pydantic import ValidationError

from libs.decision.candidates import Candidate, build_input
from libs.decision.models import Verdict
from libs.decision.report import WRITER, Answer, BuyCallText, buy_calls, is_buy_call, overview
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


def test_one_buy_is_a_buy_call() -> None:
    assert is_buy_call({"a/one": Answer(BUY, 0.51, None), "b/two": Answer(SKIP, 0.1, None)})
    assert not is_buy_call({"a/one": Answer(SKIP, 0.4, None)})
    assert not is_buy_call({})


def test_overview(tmp_path: Path) -> None:
    hpg, fpt, vcb = candidates(tmp_path, ("HPG", 71.5), ("FPT", 45), ("VCB", 40))
    listed = [hpg, fpt.model_copy(update={"entry_setup": True}), vcb.model_copy(update={"entry_setup": False})]
    assert overview(DAY, listed, ANSWERS, MODELS).splitlines() == [
        "📊 Phiên 2026-11-10: 3 mã điểm ≥ 40, 4 decider",
        "",
        "1. 🟢 HPG 🌲 71.5 · setup ? · mua 3/4 (a/one 0.62, b/two 0.70, c/three 0.55)",
        "2. 🟢 FPT 🟡 45.0 · setup ✓ · mua 2/4, thiếu 1 (a/one 0.60, b/two 0.51)",
        "3. VCB 🟡 40.0 · setup ✗ · mua 0/4, thiếu 4",
        "",
        "Số mã mua theo decider: a/one 2 · b/two 2 · c/three 1 · d/four 0",
        "🟢 = có decider báo mua (con số: xác suất mua).",
        "Màu điểm: 🟣 ≥80 · 🌲 70–80 · 🟩 60–70 · 🟡 40–60 · 🔴 20–40 · 🔵 <20",
        "setup ✓ = MACD ngày vừa cắt lên (≤ 2 phiên) và MACD tuần thấp, đang quay lên; ✗ = không; ? = chưa đủ dữ liệu.",
        "Chỉ để tham khảo, không phải khuyến nghị đầu tư.",
    ]


def test_one_buy_call_per_symbol_with_the_written_reason(tmp_path: Path) -> None:
    listed = candidates(tmp_path, ("HPG", 71.5), ("VCB", 50), ("FPT", 45), ("SSI", 42))  # VCB: no answer, no call
    writer = Writer()
    texts = buy_calls(DAY, listed, ANSWERS, MODELS[:3], writer, "x/model")
    assert texts[0].splitlines() == [
        "🟢 MUA HPG · phiên 2026-11-10",
        "Điểm 🌲 71.5 · setup ? · 3/3 decider báo mua",
        "a/one: mua 0.62",
        "b/two: mua 0.70",
        "c/three: mua 0.55",
        "",
        "why HPG",
        "",
        "Chỉ để tham khảo, không phải khuyến nghị đầu tư.",
    ]
    assert [text.splitlines()[0] for text in texts] == [
        "🟢 MUA HPG · phiên 2026-11-10",
        "🟢 MUA FPT · phiên 2026-11-10",
        "🟢 MUA SSI · phiên 2026-11-10",
    ]
    assert "a/one: mua 0.60\nb/two: mua 0.51\nc/three: bỏ 0.10\n" in texts[1]  # every decider, not only the buyers
    assert "b/two: mua 0.80\nc/three: —\n" in texts[2]  # no answer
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
    assert "Lý do các decider đã lưu:\na/one: MACD cắt lên\n" in texts[0]
    assert len(warnings) == 2
    assert "HPG" not in warnings[0]
    stored = {"HPG": {name: answer._replace(reason=None) for name, answer in ANSWERS["HPG"].items()}}
    (text,) = buy_calls(DAY, listed[:1], stored, MODELS[:2], Writer(fail={"HPG"}), "x/model", Log())
    assert "(Không có lý do: LLM lỗi.)" in text


def test_a_blank_text_is_no_answer() -> None:
    """OpenRouter turns the validation error into an LLMError, so the stored reasons are used instead."""
    with pytest.raises(ValidationError):
        BuyCallText.model_validate_json('{"text": " \\n "}')
    assert BuyCallText.model_validate_json('{"text": " MACD cắt lên. "}').text == "MACD cắt lên."
