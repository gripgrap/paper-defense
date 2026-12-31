"""판정 이유를 보여 줄 때 글 번호를 지웁니다."""
import pytest

from defense.evidence import number_values, plain_reason, shown_reason


@pytest.mark.parametrize("reason, shown", [
    ("근거 [1]에서 8천 개라고 합니다.", "근거에서 8천 개라고 합니다."),
    ("근거 [2]의 숫자와 다릅니다.", "근거의 숫자와 다릅니다."),
    ("근거 [1]은 다릅니다.", "근거는 다릅니다."),
    ("근거 [3]이 말하는 값", "근거가 말하는 값"),
    ("근거 [1]을 보면", "근거를 보면"),
    ("근거 [1]과 [2]는 같습니다.", "근거는 같습니다."),
    ("근거[4]로 보면", "근거로 보면"),
    ("근거 [1]으로 보면", "근거로 보면"),
    ("주장은 근거 [1]과 맞습니다.", "주장은 근거와 맞습니다."),
    ("표 [1]과 2천 개", "표 [1]과 2천 개"),          # 근거가 아닌 번호는 그대로 둡니다
])
def test_source_number_is_removed_with_the_right_particle(reason, shown):
    assert plain_reason(reason) == shown


QUOTE = "Our dataset contains 127k questions with answers, obtained from 8k conversations."
CLAIM = "CoQA 데이터셋은 약 2천 개의 대화와 5만 개의 질문‑답변 쌍을 제공한다."


def _finding(reason: str) -> dict:
    return {"claim": CLAIM, "relation": "어긋남", "reason": reason,
            "evidence": {"quote": QUOTE, "text": QUOTE, "role": "main", "title": "T", "page": 100, "place": ""}}


@pytest.mark.parametrize("text", ["127k", "127,000", "12만 7천", "127천", "127 thousand", "127000"])
def test_same_value_written_in_different_ways(text):
    assert number_values(text) == {127000.0}


def test_values_in_a_sentence():
    assert number_values("대화 8천 개, 질문과 답 12만 7천 개") == {8000.0, 127000.0}
    assert number_values("1장의 #6 특징, F1 59.4, 2018년") == {59.4, 2018.0}     # 단위 없는 한 자리 수는 보지 않습니다


def test_reason_with_a_value_not_in_the_quote_or_claim_is_hidden():
    assert shown_reason(_finding("근거는 8천 개 대화와 127만 개 질문‑답변 쌍을 제시해 다릅니다.")) == ""
    shown = "근거는 8천 개 대화와 12만 7천 개 질문‑답변 쌍을 제시해 다릅니다."
    assert shown_reason(_finding(shown)) == shown
    assert shown_reason(_finding("근거 [1]은 127천 개라고 하고 주장은 5만 개라고 합니다.")) == "근거는 127천 개라고 하고 주장은 5만 개라고 합니다."
    assert shown_reason(_finding("근거는 숫자가 다릅니다.")) == "근거는 숫자가 다릅니다."


def test_single_digit_measurement_does_not_match_section_or_decimal():
    item = {"claim": "성능이 20점 떨어졌다", "evidence": {"quote": "F1 change 1.5"}}
    assert not shown_reason({**item, "reason": "실제로는 1점 이하입니다."})
    assert shown_reason({**item, "reason": "실제로는 1.5점입니다."})
    assert number_values("제1장, 표 2, 3%, 4초") == {3, 4}
