"""가짜 모델과 가짜 검색으로 흐름의 갈림길을 모두 확인합니다. API 키가 필요 없습니다."""
from dataclasses import replace

import pytest
import requests
from langchain_core.documents import Document
from langgraph.types import Command

from defense import graph as g
from defense import guide
from defense import judge, llm, questions
from defense.report import make_report, report_items

MAIN = "Removing both features causes the performance to drop dramatically."
CORE = "The reference paper reports an accuracy of 73.6 on the test set."


def doc(text, role, page):
    return Document(page_content=text, metadata={"role": role, "title": "참고 논문", "page": page,
                                                 "chunk_id": f"{role}-{page}"})


class Fake:
    """relations: 판정을 부를 때마다 차례로 돌려줄 결과. 마지막 값은 계속 씁니다.
    claims: 답변마다 뽑을 주장 수. 목록이면 relations처럼 차례로 씁니다.
    specific: 일치 재확인 결과. 차례로 쓰고 마지막 값은 계속 씁니다. 예외를 넣으면 그 호출이 실패합니다.
    reason: 판정이 돌려줄 이유."""

    def __init__(self, monkeypatch, relations, confirm=True, claims=1, enough=(True,), specific=(True,), reason="이유."):
        self.relations, self.confirm = list(relations), confirm
        self.specific, self.reason = list(specific), reason
        self.specific_asked = []      # 일치 재확인에 준 질문
        self.n_claims = list(claims) if isinstance(claims, list) else [claims]
        self.enough = list(enough)
        self.roles, self.steps = [], []
        monkeypatch.setattr(questions, "make_questions", lambda: [
            {"kind": "공통", "topic": f"주제{i}", "question": f"질문{i}", "basis": None} for i in (1, 2)])
        monkeypatch.setattr(g, "search", self.search)
        monkeypatch.setattr(guide, "search", self.search)
        monkeypatch.setattr(guide, "stored_chunk", lambda chunk_id, role: None)
        monkeypatch.setattr(guide, "previous_chunk", lambda doc: None)
        # 보고서의 답변에 쓸 문장. 테스트에서 바꿔 끼우거나 예외를 넣을 수 있습니다
        self.picks = guide.Picks(sentences=[{"source": 1, "quote": MAIN, "meaning": "두 특징을 모두 빼면 성능이 크게 떨어집니다."}])
        monkeypatch.setattr(g, "log_call", lambda *a: None)
        monkeypatch.setattr(judge, "call_json", self.call)
        monkeypatch.setattr(guide, "call_json", self.call)
        self.graph, self.config = g.build_graph(), g.run_config("t")
        self.state = self.graph.invoke({}, self.config)

    def search(self, query, k, roles):
        self.roles.append(roles)
        return [(doc(MAIN, "main", 47), 1.0), (doc(CORE, "core", 6), 0.5)]

    def call(self, step, model, prompt, schema, **v):
        self.steps.append(step)
        prompt.format_messages(**v)
        if schema is judge.Claims:
            n = self.n_claims.pop(0) if len(self.n_claims) > 1 else self.n_claims[0]
            return schema(claims=[{"claim": f"주장{i}", "query": "q"} for i in range(n)])
        if schema is judge.NewQuery:
            return schema(query="other")
        if schema is judge.Grade:
            return schema(enough=self.enough.pop(0) if len(self.enough) > 1 else self.enough[0])
        if schema is judge.Specific:
            self.specific_asked.append(v["question"])
            value = self.specific.pop(0) if len(self.specific) > 1 else self.specific[0]
            if isinstance(value, Exception):
                raise value
            return schema(reason="비교", specific=value)
        if schema is judge.Advice:
            return schema(advice="제안")
        if schema is guide.Picks:
            if isinstance(self.picks, Exception):
                raise self.picks
            return self.picks
        if schema is judge.Check:
            if self.confirm == "broken":
                raise llm.LLMFormatError("x")
            return schema(contradiction=self.confirm)
        relation = self.relations.pop(0) if len(self.relations) > 1 else self.relations[0]
        relation, source, quote = (relation + (None, None))[:3] if isinstance(relation, tuple) else (relation, None, None)
        source = source or 1
        return schema(relation=relation, source=source, quote=quote or [MAIN, CORE][source - 1], reason=self.reason)

    def answer(self, text="답변"):
        self.state = self.graph.invoke(Command(resume=text), self.config)
        return self.state

    @property
    def last(self):
        return (self.state["turns"] or self.state["history"][-1]["turns"])[-1]


def test_supported_moves_to_next_question(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    s = f.answer()
    assert f.last["verdict"] == "일치" and s["current"] == 1 and s["prompt"] == "질문2"
    assert "모순 재확인" not in f.steps


def test_contradiction_is_asked_again_at_most_twice_with_page(monkeypatch):
    f = Fake(monkeypatch, ["어긋남"])
    for n in (1, 2):
        s = f.answer()
        assert s["current"] == 0 and s["follow_ups"] == n
        assert "47쪽" in s["prompt"] and MAIN in s["prompt"]
    s = f.answer()
    assert s["current"] == 1 and s["follow_ups"] == 0 and len(s["history"][0]["turns"]) == 3


def test_corrected_answer_stops_the_follow_up(monkeypatch):
    f = Fake(monkeypatch, ["어긋남", "일치"])
    f.answer()
    s = f.answer("고친 답변")
    assert s["current"] == 1 and [t["verdict"] for t in s["history"][0]["turns"]] == ["모순", "일치"]


@pytest.mark.parametrize("confirm", [False, "broken"])
def test_unconfirmed_contradiction_is_not_pressed(monkeypatch, confirm):
    f = Fake(monkeypatch, ["어긋남"], confirm=confirm)
    s = f.answer()
    assert f.last["verdict"] == "근거 없음" and f.last["note"] and s["current"] == 1


def test_main_first_stops_when_main_paper_is_sufficient(monkeypatch):
    monkeypatch.setattr(g, "settings", replace(g.settings, main_first=True))
    f = Fake(monkeypatch, ["일치"])
    f.answer()
    assert f.roles == [("main",)]
    assert f.last["verdict"] == "일치"


@pytest.mark.parametrize("enabled, first", [(False, ("main", "core")), (True, ("main",))])
def test_no_evidence_searches_twice_more_and_opens_extra_references(monkeypatch, enabled, first):
    monkeypatch.setattr(g, "settings", replace(g.settings, main_first=enabled))
    f = Fake(monkeypatch, ["일치"], enough=[False])
    s = f.answer()
    assert "판정" not in f.steps
    assert f.last["verdict"] == "근거 없음" and s["current"] == 1
    assert f.roles == [first] + [("main", "core", "extra")] * 2


def test_invented_quote_is_not_accepted(monkeypatch):
    f = Fake(monkeypatch, [("어긋남", 1, "This sentence is not in the paper.")])
    f.answer()
    assert f.last["verdict"] == "근거 없음"


def test_reference_difference_asks_reason_once(monkeypatch):
    f = Fake(monkeypatch, [("어긋남", 2)])
    s = f.answer()
    assert f.last["verdict"] == "참고문헌과 다름" and "참고 논문 6쪽" in s["prompt"] and s["current"] == 0
    assert "모순 재확인" not in f.steps
    assert f.answer()["current"] == 1


def test_same_table_in_a_reference_is_checked_in_the_main_paper(monkeypatch):
    """같은 표가 참고문헌에도 있으면 내 논문을 근거로 삼습니다."""
    f = Fake(monkeypatch, [("어긋남", 2), "어긋남"])
    f.answer()
    assert f.last["verdict"] == "모순" and f.last["findings"][0]["evidence"]["role"] == "main"
    assert f.roles[-1] == ("main",)


def test_found_claims_are_kept_while_missing_ones_are_searched_again(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=2, enough=[True, False, True])
    f.answer()
    assert f.last["verdict"] == "일치" and len(f.roles) == 3


def test_answer_without_claims_skips_search(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=0)
    s = f.answer("모르겠습니다")
    assert f.last["verdict"] == "근거 없음" and f.last["no_claim"] and f.last["note"] == g.BLANK_GUIDE
    assert f.roles == [] and f.steps == ["주장 추출"]
    assert s["current"] == 0 and s["prompt"] == "질문1" and s["follow_ups"] == 0 and s["blank_repeats"] == 1


def _tags(history):
    return {i["number"]: i["tag"] for i in report_items(history)}


def test_two_blank_answers_move_on_as_not_answered(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=0)
    f.answer("모르겠어")
    s = f.answer("ㅁㄴㅇㄹ")
    assert s["current"] == 1 and s["blank_repeats"] == 0 and s["prompt"] == "질문2"
    assert s["history"][0]["turns"][-1]["note"] == g.BLANK_CLOSING
    f.n_claims = [1]
    s = f.answer()
    assert _tags(s["history"]) == {1: "답변하지 못함", 2: "처음부터 일치"}
    assert s["history"][0]["advice"] == judge.BLANK_ADVICE
    record = make_report(s["history"]).split("# 심문 기록")[1]
    assert record.count("판정: 답변하지 못함") == 2 and "판정: 근거 없음" not in record
    assert s["history"][0]["turns"][0]["verdict"] == "근거 없음"     # 내부 판정 값은 그대로입니다


def test_blank_then_correct_answer_is_supported(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=[0, 1])
    f.answer("모르겠어")
    s = f.answer("둘 다 빼면 크게 떨어집니다")
    assert s["current"] == 1 and [t["verdict"] for t in s["history"][0]["turns"]] == ["근거 없음", "일치"]
    assert _tags(s["history"])[1] == "처음부터 일치"


def test_blank_answer_does_not_use_up_contradiction_follow_ups(monkeypatch):
    """모순, 무응답, 모순, 모순: 모순 재질문은 그대로 두 번 하고, 무응답 뒤에는 같은 재질문을 다시 묻습니다."""
    f = Fake(monkeypatch, ["어긋남"], claims=[1, 0, 1, 1])
    s = f.answer("거의 그대로입니다")
    pressed = s["prompt"]
    assert s["follow_ups"] == 1 and "47쪽" in pressed
    s = f.answer("모르겠어")
    assert s["follow_ups"] == 1 and s["blank_repeats"] == 1 and s["prompt"] == pressed
    s = f.answer("그래도 그대로입니다")
    assert s["current"] == 0 and s["follow_ups"] == 2
    s = f.answer("역시 그대로입니다")
    assert s["current"] == 1
    turns = s["history"][0]["turns"]
    assert [t["verdict"] for t in turns] == ["모순", "근거 없음", "모순", "모순"]
    assert [t["prompt"] for t in turns[1:3]] == [pressed, pressed]


def test_contradiction_stays_after_two_blank_answers(monkeypatch):
    f = Fake(monkeypatch, ["어긋남"], claims=[1, 0, 0])
    f.answer("거의 그대로입니다")
    f.answer("모르겠어")
    s = f.answer("잘 기억나지 않습니다")
    assert s["current"] == 1 and len(s["history"][0]["turns"]) == 3
    item = next(i for i in report_items(s["history"]) if i["number"] == 1)
    assert item["tag"] == "모순이 남음" and item["last_answer"] == "거의 그대로입니다"


def test_claim_without_evidence_is_still_no_evidence(monkeypatch):
    f = Fake(monkeypatch, ["일치"], enough=[False])
    s = f.answer("유의성 검정을 했습니다")
    assert f.last["verdict"] == "근거 없음" and not f.last["no_claim"] and s["current"] == 1


def test_contradiction_with_an_earlier_answer(monkeypatch):
    f = Fake(monkeypatch, ["일치", ("어긋남", 3, "둘 다 빼면 성능이 크게 떨어집니다")])
    f.answer("둘 다 빼면 성능이 크게 떨어집니다.")
    s = f.answer("거의 그대로입니다.")
    assert f.last["verdict"] == "모순" and "1번 질문에 한 답변" in s["prompt"]


def test_report_after_the_last_question(monkeypatch):
    f = Fake(monkeypatch, ["어긋남", "일치"])
    for _ in range(3):
        s = f.answer()
    assert "__interrupt__" not in s
    report = make_report(s["history"])
    assert "2개 중 0개" in report and "고쳐서 일치" in report and "처음부터 일치" in report
    assert "내 논문 47쪽" in report and "다시 한 답변 1" in report


def test_advice_is_the_corrected_answer_or_a_suggestion(monkeypatch):
    f = Fake(monkeypatch, ["어긋남", "일치", "어긋남"])
    for text in ("처음", "고친 답변", "a", "b", "c"):
        s = f.answer(text)
    assert [h["advice"] for h in s["history"]] == ["고친 답변", "제안"]


def test_restart_current_and_just_finished_question(monkeypatch):
    f = Fake(monkeypatch, ["어긋남", "일치"])
    f.answer()
    g.restart_question(f.graph, f.config, 1)
    s = f.graph.get_state(f.config).values
    assert s["current"] == 0 and s["turns"] == [] and s["follow_ups"] == 0 and s["prompt"] == "질문1"
    assert f.answer()["current"] == 1
    g.restart_question(f.graph, f.config, 1)
    assert f.graph.get_state(f.config).values["history"] == []
    f.answer(), f.answer()
    g.restart_question(f.graph, f.config, 2)
    s = f.graph.get_state(f.config).values
    assert s["current"] == 1 and len(s["history"]) == 1
    assert "__interrupt__" not in f.answer()
    with pytest.raises(ValueError):
        g.restart_question(f.graph, f.config, 1)

def test_question_with_invented_quote_falls_back(monkeypatch):
    calls = []
    def call(*a, **v):
        calls.append(v["context"])
        return questions.Draft(question="q", source=1, quote="not in the paper at all")
    monkeypatch.setattr(questions, "call_json", call)
    monkeypatch.setattr(questions, "search", lambda *a, **k: [(doc(MAIN, "main", 47), 1.0), (doc(CORE, "main", 6), 1.0)])
    assert questions.make_question("한계", "q", "지시", "예비 질문") == {
        "kind": "한계", "topic": "연구의 한계", "question": "예비 질문", "basis": None}
    assert len(calls) == 3


@pytest.mark.parametrize("text", [
    '{"contradiction": true}', '```json\n{"contradiction": true}\n```',
    '<think>{"contradiction": false}</think>{"contradiction": true}', '형식 {x} 예시 {"contradiction": false} 결론 {"contradiction": true}'])
def test_parse_json(text):
    assert llm.parse_json(text, judge.Check).contradiction is True


def test_parse_json_rejects_text():
    with pytest.raises(llm.LLMFormatError):
        llm.parse_json("모순입니다.", judge.Check)


def test_undecided_claim_is_searched_again_even_if_evidence_looked_enough(monkeypatch):
    f = Fake(monkeypatch, ["없음"])
    f.answer()
    assert f.last["verdict"] == "근거 없음" and len(f.roles) == 3
    f = Fake(monkeypatch, ["없음", "일치"])
    f.answer()
    assert f.last["verdict"] == "일치" and len(f.roles) == 2


def test_decided_claims_are_not_judged_again(monkeypatch):
    f = Fake(monkeypatch, ["일치", "없음", "일치"], claims=2)
    f.answer()
    assert f.last["verdict"] == "일치" and f.steps.count("판정") == 3


def test_searched_again_docs_are_added_to_earlier_ones(monkeypatch):
    f = Fake(monkeypatch, ["없음"])
    pages = iter([1, 2, 1])
    monkeypatch.setattr(g, "search", lambda *a, **k: [(doc(MAIN, "main", next(pages)), 1.0)])
    f.answer()
    assert [d.metadata["page"] for d in f.state["claims"][0]["docs"]] == [1, 2]


def test_main_paper_is_always_among_the_docs():
    ranked = [doc("x", "core", i) for i in range(6)] + [doc("x", "main", i) for i in range(3)]
    assert [d.metadata["chunk_id"] for d in g._pick(ranked)] == ["core-0", "core-1", "main-0", "main-1"]
    assert [d.metadata["chunk_id"] for d in g._pick(ranked[::-1])] == ["main-2", "main-1", "main-0", "core-5"]


def test_unverified_answers_are_not_used_as_evidence(monkeypatch):
    f = Fake(monkeypatch, ["없음"])
    f.answer("근거 없는 답변")
    assert g._earlier_answers(f.state) == []


def test_note_says_when_some_claims_were_left_out(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=4)
    f.answer()
    assert len(f.last["findings"]) == 3 and "3가지만 확인" in f.last["note"] and f.last["partial"]
    assert g._earlier_answers(f.state) == []       # 다 확인하지 못한 답변은 다음 판정의 기준이 아닙니다


def test_advice_with_a_number_not_in_the_paper_is_dropped(monkeypatch):
    turn = {"verdict": "모순", "answer": "a", "findings": [{"relation": "어긋남", "evidence": {
        "role": "main", "title": "T", "page": 46, "place": "", "quote": "F1 is 59.4", "text": "F1 is 59.4"}}]}
    for text, kept in (("59.4로 떨어집니다.", True), ("61.2로 떨어집니다.", False)):
        monkeypatch.setattr(judge, "call_json", lambda *a, **k: judge.Advice(advice=text))
        assert (judge.make_advice("q", [turn]) == text) == kept


def test_vague_supported_answer_is_asked_once_more_without_hints(monkeypatch):
    f = Fake(monkeypatch, ["일치"], specific=[False, True])
    s = f.answer("최적화된 최신 기술이 사용되었기 때문에")
    vague = f.last
    assert s["current"] == 0 and s["prompt"] == "질문1"     # 같은 질문을 다시 묻습니다
    assert vague["vague"] and vague["verdict"] == "근거 없음" and vague["findings"] == []
    assert vague["note"] == g.VAGUE_GUIDE and "쪽" not in vague["note"] and MAIN not in str(vague)
    s = f.answer("두 특징을 모두 빼면 성능이 크게 떨어집니다.")
    assert s["current"] == 1 and [t["verdict"] for t in s["history"][0]["turns"]] == ["근거 없음", "일치"]
    assert report_items(s["history"])[0]["tag"] == "고쳐서 일치"


def test_vague_twice_ends_as_no_evidence_and_is_not_an_earlier_answer(monkeypatch):
    f = Fake(monkeypatch, ["일치"], specific=[False])
    f.answer("좋은 기술이라서")
    s = f.answer("여러 이유가 있어서")
    last = s["history"][0]["turns"][-1]
    assert s["current"] == 1 and last["verdict"] == "근거 없음" and last["note"] == g.VAGUE_NOTE and last["vague"]
    assert g._earlier_answers(s) == []
    assert f.steps.count("일치 재확인") == 2


def test_vague_shares_the_repeat_with_a_blank_answer(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=[0, 1], specific=[False])
    f.answer("모르겠습니다")
    s = f.answer("좋은 기술이라서")        # 이미 한 번 다시 물었으므로 더 묻지 않습니다
    assert s["current"] == 1 and s["history"][0]["turns"][-1]["note"] == g.VAGUE_NOTE


@pytest.mark.parametrize("error", [requests.ConnectionError("x"), llm.LLMFormatError("x")])
def test_failed_specific_check_keeps_the_verdict(monkeypatch, error):
    f = Fake(monkeypatch, ["일치"], specific=[error])
    s = f.answer()
    assert s["current"] == 1 and f.last["verdict"] == "일치" and not f.last["vague"] and f.last["findings"]


@pytest.mark.parametrize("relation", ["어긋남", "없음"])
def test_specific_check_only_for_supported(monkeypatch, relation):
    f = Fake(monkeypatch, [relation], specific=[False])
    f.answer()
    assert "일치 재확인" not in f.steps and not f.last["vague"]


def test_vague_answer_to_a_follow_up_is_checked_with_both_and_asked_the_original(monkeypatch):
    f = Fake(monkeypatch, ["어긋남", "일치"], specific=[False, True])
    follow = f.answer("대화 약 2천 개입니다.")["prompt"]
    assert "47쪽" in follow and MAIN in follow
    s = f.answer("논문 쪽이 맞습니다.")
    # 재질문에 짧게 한 답도 무엇에 대한 답인지 알 수 있게 원래 질문과 재질문을 함께 줍니다
    assert f.specific_asked[0] == f"질문1\n(다시 물은 말) {follow}"
    # 다시 물을 때는 쪽수와 원문이 든 재질문이 아니라 원래 질문을 보여 줍니다
    assert s["current"] == 0 and s["prompt"] == "질문1" and f.last["vague"]
    s = f.answer("대화 8천 개입니다.")
    assert f.specific_asked[1] == "질문1"
    assert s["current"] == 1 and [t["verdict"] for t in s["history"][0]["turns"]] == ["모순", "근거 없음", "일치"]


def test_blank_answer_to_a_follow_up_is_still_asked_the_follow_up(monkeypatch):
    f = Fake(monkeypatch, ["어긋남"], claims=[1, 0])
    follow = f.answer()["prompt"]
    assert f.answer("모르겠습니다")["prompt"] == follow


def test_vague_note_does_not_say_how_many_claims_were_checked(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=4, specific=[False])
    f.answer("좋은 기술이라서")
    assert f.last["note"] == g.VAGUE_GUIDE
    s = f.answer("여러 이유가 있어서")
    assert s["history"][0]["turns"][-1]["note"] == g.VAGUE_NOTE


def test_follow_up_shows_the_reason_without_the_source_number(monkeypatch):
    f = Fake(monkeypatch, ["어긋남"], reason="근거 [1]은 두 특징을 빼면 성능이 떨어진다고 합니다.")
    s = f.answer()
    assert "근거는 두 특징을 빼면 성능이 떨어진다고 합니다. 어느 쪽이 맞습니까?" in s["prompt"] and "[1]" not in s["prompt"]


def test_follow_up_hides_a_reason_with_a_value_not_in_the_quote(monkeypatch):
    f = Fake(monkeypatch, ["어긋남"], reason="근거는 127만 개라고 합니다.")
    s = f.answer()
    assert s["prompt"] == f"내 논문 47쪽의 “{MAIN}”와 어긋납니다. 어느 쪽이 맞습니까?"
