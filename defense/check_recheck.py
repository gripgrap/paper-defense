"""모순 재확인만 따로 시험합니다. 정답 근거를 주고, 모순 5개와 일치 5개를 제대로 가르는지 봅니다.

실행: uv run python -m defense.check_recheck
"""
import json
import time

from langchain_core.prompts import ChatPromptTemplate

from . import judge
from .config import require_api_key, settings
from .eval_answers import ITEMS_PATH
from .evidence import find_quote, to_evidence
from .ingest import load_all
from .llm import LLMFormatError, call_json

# 비교용: 이유를 쓰지 않고 바로 답하는 방식
short_prompt = ChatPromptTemplate.from_messages([
    ("system", """주장과 근거가 정말 모순인지 확인하세요. 둘이 동시에 참일 수 없을 때만 true입니다.
조건이나 대상이 다르거나, 표현만 다르거나, 확실하지 않으면 false입니다.
이 JSON만 출력하세요: {{"contradiction": true}} 또는 {{"contradiction": false}}"""),
    judge.check_prompt.messages[1],
])
METHODS = {"바로 답하기": short_prompt, "이유 먼저 쓰기": judge.check_prompt}


def load_cases() -> list[tuple[dict, dict]]:
    """근거가 있는 문제와, 정답 문장이 들어 있는 글을 짝짓습니다."""
    _, chunks = load_all()
    cases = []
    for item in json.loads(ITEMS_PATH.read_text(encoding="utf-8")):
        if not item["quote"]:
            continue
        doc = next(c for c in chunks if c.metadata["paper_id"] == item["paper_id"]
                   and c.metadata["page"] in item["pages"] and find_quote(item["quote"], c.page_content))
        cases.append((item, to_evidence(doc, item["quote"])))
    return cases


def main() -> None:
    require_api_key()
    cases = load_cases()
    for name, prompt in METHODS.items():
        print(f"\n[{name}] {settings.check_model}")
        correct, start = 0, time.perf_counter()
        for item, evidence in cases:
            expected = item["expected"] == judge.CONTRADICTION
            try:
                result = call_json("재확인 시험", settings.check_model, prompt, judge.Check, question=item["question"],
                                   claim=item["answer"], text=evidence["text"], quote=evidence["quote"])
                answer, reason = result.contradiction, result.reason or ""
            except LLMFormatError:
                answer, reason = None, "답을 알아볼 수 없음"
            correct += answer == expected
            print(f"{'O' if answer == expected else 'X'} {item['id']:>2}번 정답 {'모순' if expected else '모순 아님'} {reason[:120]}")
        print(f"맞힌 수 {correct}/{len(cases)}, 한 번에 평균 {(time.perf_counter() - start) / len(cases):.1f}초")


if __name__ == "__main__":
    main()
