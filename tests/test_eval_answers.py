"""평가 점수를 바르게 세는지 확인합니다. API 키가 필요 없습니다."""
import json

import pytest
from langchain_core.documents import Document

from defense import eval_answers as e
from tests.test_graph import MAIN, Fake

ITEM = {"id": 1, "expected": "모순", "topic": "t", "question": "q", "answer": "a", "pages": [46, 47], "paper_id": "chen2018"}


def test_items_are_balanced():
    items = json.loads(e.ITEMS_PATH.read_text(encoding="utf-8"))
    assert [sum(i["expected"] == v for i in items) for v in ("모순", "일치", "근거 없음")] == [5, 5, 5]


@pytest.mark.parametrize("relation, verdict, page", [("어긋남", "모순", 47), ("일치", "일치", 47), ("없음", "근거 없음", None)])
def test_ours_stops_at_the_verdict(monkeypatch, relation, verdict, page):
    fake = Fake(monkeypatch, [relation])
    result = e.ask_ours(ITEM)
    assert (result["verdict"], [x["page"] for x in result["evidence"]]) == (verdict, [page] if page else [])
    assert "답변 제안" not in fake.steps       # 재질문과 조언에 걸리는 시간은 재지 않습니다


@pytest.mark.parametrize("page, on_page", [(47, True), (48, False)])
def test_baseline_quote_must_be_on_the_page(monkeypatch, page, on_page):
    pages = [Document(page_content=MAIN if n == 47 else "Other text.",
                      metadata={"role": "main", "title": "Chen(2018)", "page": n}) for n in (47, 48)]
    seen = {}

    def answer(step, model, prompt, schema, **v):
        seen.update(v)
        prompt.format_messages(**v)
        return schema(verdict="모순", source="내 논문 Chen(2018)", page=page, quote=MAIN, reason="")

    monkeypatch.setattr(e, "call_json", answer)
    row = e.score(ITEM, e.ask_whole_paper(ITEM, pages), pages)
    assert (row["quotes_on_page"], row["correct_with_page"], row["correct"]) == (on_page, on_page, True)
    assert "[내 논문 Chen(2018) 47쪽]" in seen["papers"]


def test_summary_counts_false_accusations_and_errors():
    def row(expected, verdict, seconds=5.0, page=None, error=""):
        return {"expected": expected, "verdict": verdict, "correct": expected == verdict, "seconds": seconds, "calls": 4,
                "quotes": int(verdict in ("모순", "일치")), "quotes_on_page": int(bool(page)),
                "correct_with_page": expected == verdict and (bool(page) or expected == "근거 없음"), "error": error}

    s = e.summarize([row("모순", "모순", page=46), row("모순", "오류", 60.0, error="x"),
                     row("일치", "모순", 15.0), row("근거 없음", "근거 없음")])
    assert s["근거 없음을 모순으로 봄"] == "0/1"
    assert (s["모순 찾음"], s["잘못된 추궁"], s["일치 맞힘"], s["근거 없음 맞힘"]) == ("1/2", "1/1", "0/1", "1/1")
    assert (s["인용문이 그 쪽에 있음"], s["판정과 근거 쪽이 모두 맞음"]) == ("1/2", "2/4")
    assert (s["평균 시간(초, 오류 제외)"], s["10초 안에 정상 완료"], s["오류"]) == (8.3, "2/4", 1)
    assert (s["가장 오래 걸린 시간(초)"], s["평균 호출 횟수"]) == (60.0, 4.0)
