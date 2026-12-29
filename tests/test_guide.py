"""보고서의 '이렇게 답하세요', 답변 틀, 답변에 쓸 논문 문장. 모델이 고른 문장을 코드가 걸러 내는지 봅니다."""
from test_api import answer, client  # noqa: F401  (client는 pytest fixture)
from test_graph import CORE, MAIN, Fake, doc

from defense import guide, llm, questions
from defense.evidence import to_evidence
from defense.report import make_report, report_items

BASIS = to_evidence(doc(CORE, "main", 6), CORE)


def _item(kind: str, *turns: dict, basis: dict | None = BASIS) -> dict:
    return {"kind": kind, "topic": "주제", "question": "질문", "basis": basis, "turns": list(turns)}


def _turn(verdict: str = "근거 없음", findings: list | None = None, no_claim: bool = False) -> dict:
    return {"prompt": "질문", "answer": "답", "verdict": verdict, "findings": findings or [], "note": "", "partial": False,
            "no_claim": no_claim, "trace": []}


def test_tips_and_frame_come_from_code_and_the_picked_translation(monkeypatch):
    Fake(monkeypatch, ["일치"])
    result = guide.make_guide(_item("한계", _turn(no_claim=True), basis=None))      # 참고할 글: [1] MAIN, [2] CORE
    assert result["tips"] == guide.TIPS["한계"]
    assert result["frame"] == [
        {"text": "논문 47쪽에서 밝힌 내용입니다. 두 특징을 모두 빼면 성능이 크게 떨어집니다.", "blank": False},
        {"text": "[이 한계가 결과에 준 영향]", "blank": True}, {"text": "[보완할 방법]", "blank": True}]
    assert result["sentences"] == [{"quote": MAIN, "location": "내 논문 47쪽", "page": 47, "where": "논문",
                                    "meaning": "두 특징을 모두 빼면 성능이 크게 떨어집니다."}]


def test_contradiction_puts_the_correction_and_its_sentence_first(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    against = to_evidence(doc(CORE, "main", 6), CORE)
    item = _item("맞춤 2", _turn("모순", [{"claim": "c", "relation": "어긋남", "reason": "", "evidence": against}]), basis=None)
    f.picks.sentences[0].source = 2      # 참고할 글: [1] 어긋난 문장의 글, [2] MAIN
    result = guide.make_guide(item)
    assert result["tips"] == [guide.CORRECT_FIRST] + guide.TIPS["맞춤 2"]
    assert [s["quote"] for s in result["sentences"]] == [CORE, MAIN]
    # 모델이 번역하지 않은 어긋난 문장은 답변 틀에 넣지 않고 원문으로만 보여 줍니다
    assert result["frame"][0]["text"] == "논문 47쪽에서 밝힌 내용입니다. 두 특징을 모두 빼면 성능이 크게 떨어집니다."


def test_missing_quote_falls_back_to_the_basis_and_hides_the_frame(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    f.picks = guide.Picks(sentences=[{"source": 1, "quote": "This sentence is not in the paper.", "meaning": "없는 문장입니다."}])
    result = guide.make_guide(_item("연구 기여", _turn(no_claim=True)))
    assert [s["quote"] for s in result["sentences"]] == [CORE] and result["frame"] == []
    assert result["dropped"] == [{"text": "This sentence is not in the paper.", "reason": "인용문이 그 글에 없음"}]
    tips_only = guide.make_guide(_item("연구 기여", _turn(no_claim=True), basis=None))
    assert tips_only["sentences"] == [] and tips_only["frame"] == [] and tips_only["tips"] == guide.TIPS["연구 기여"]


def test_meaning_with_a_number_not_in_the_quote_is_dropped_alone(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    f.picks = guide.Picks(sentences=[{"source": 1, "quote": MAIN, "meaning": "성능이 19.4점 떨어집니다."}])
    result = guide.make_guide(_item("맞춤 1", _turn(no_claim=True), basis=None))
    assert result["sentences"][0]["quote"] == MAIN and result["sentences"][0]["meaning"] == ""
    assert result["frame"] == [] and result["dropped"][0]["reason"] == "뜻에 원문에 없는 숫자"


def test_report_is_made_even_when_the_format_breaks(monkeypatch):
    f = Fake(monkeypatch, ["일치"], claims=[0, 0, 1])
    for text in ("모르겠어", "모르겠어", "맞는 답"):
        state = f.answer(text)
    f.picks = llm.LLMFormatError("x")
    history = guide.add_guides(state["history"])
    tags = {i["number"]: (i["tag"], i["guide"] is not None) for i in report_items(history)}
    assert tags == {1: ("답변하지 못함", True), 2: ("처음부터 일치", False)}
    report = make_report(history)
    assert "1. 질문이 가리키는 결과나 사례를 먼저 정확히 말하세요." in report and "답변 틀" not in report


def test_guide_only_in_the_report_and_made_once(client):  # noqa: F811
    fake, c = client(["어긋남", "일치"])
    s = c.post("/sessions", json={}).json()
    during = [answer(c, s["id"], text).text for text in ("거의 그대로입니다", "크게 떨어집니다", "x")]
    during.append(c.get(f"/sessions/{s['id']}").text)
    assert not any("guide" in text or "답변 틀" in text or "이렇게 답하세요" in text for text in during)
    report = c.get(f"/sessions/{s['id']}/report").json()
    assert report["to_fix"][0]["guide"]["frame"] and "advice" in report["to_fix"][0]
    c.get(f"/sessions/{s['id']}/report")
    pdf = c.get(f"/sessions/{s['id']}/report.pdf")
    assert pdf.status_code == 200 and fake.steps.count("답변에 쓸 문장") == 1     # 고쳐서 일치 1개, 처음 열 때 한 번만


def test_method_question_about_another_studys_method_is_regenerated(monkeypatch):
    others = "FlowQA (Huang et al., 2018) stacks single-turn models along the conversational flow."
    ours = "We choose bigram hashing because it keeps speed and memory efficiency."
    drafts = [questions.Draft(question="왜 FlowQA를 골랐습니까?", source=1, quote=others),
              questions.Draft(question="왜 bigram 해싱을 골랐습니까?", source=1, quote=ours)]
    monkeypatch.setattr(questions, "call_json", lambda *a, **v: drafts.pop(0))
    monkeypatch.setattr(questions, "search", lambda *a, **k: [(doc(others, "main", 121), 1.0), (doc(ours, "main", 83), 1.0)])
    made = questions.make_question("방법 선택", "q", "지시", "예비 질문")
    assert made["question"] == "왜 bigram 해싱을 골랐습니까?" and made["basis"]["quote"] == ours and not drafts
    # 다른 유형은 다른 연구를 근거로 물어도 됩니다
    drafts[:] = [questions.Draft(question="FlowQA의 한계는 무엇입니까?", source=1, quote=others)]
    assert questions.make_question("한계", "q", "지시", "예비 질문")["basis"]["quote"] == others


def test_translation_rules_are_in_the_prompt():
    system = guide.pick_prompt.messages[0].prompt.template
    assert "127k는 127k" in system and "원문보다 강한 말" in system and "원문에 없는 주어" in system


def test_quote_starting_mid_sentence_is_dropped_but_not_the_contradiction(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    f.picks = guide.Picks(sentences=[{"source": 1, "quote": "features causes the performance to drop dramatically.",
                                      "meaning": "성능이 크게 떨어집니다."}])
    result = guide.make_guide(_item("맞춤 1", _turn(no_claim=True), basis=None))
    assert result["sentences"] == [] and result["dropped"][0]["reason"] == "문장 중간부터 잘림"
    lower = to_evidence(doc("the reference paper reports an accuracy of 73.6 on the test set.", "main", 6),
                        "the reference paper reports an accuracy of 73.6 on the test set.")
    item = _item("맞춤 2", _turn("모순", [{"claim": "c", "relation": "어긋남", "reason": "", "evidence": lower}]), basis=None)
    assert guide.make_guide(item)["sentences"][0]["quote"] == lower["quote"]     # 어긋난 근거는 소문자여도 둡니다


def test_meaning_with_a_number_read_without_its_exponent_is_dropped(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    quote = "We map the bigrams to 224 bins with an unsigned murmur3 hash."
    f.picks = guide.Picks(sentences=[{"source": 1, "quote": quote, "meaning": "빅그램을 224개 구간에 넣습니다."}])
    monkeypatch.setattr(guide, "_lost_numbers", lambda evidence: frozenset({"224"}))     # 원문은 2의 24제곱
    result = guide.make_guide(_item("맞춤 1", _turn(no_claim=True), basis=to_evidence(doc(quote, "main", 83), quote)))
    assert result["sentences"][0]["meaning"] == "" and result["frame"] == []
    assert result["dropped"][0]["reason"] == "PDF에서 지수가 붙어 읽힌 숫자"


def test_contradiction_shows_the_reason_or_only_the_quote(monkeypatch):
    f = Fake(monkeypatch, ["일치"])
    f.picks.sentences[0].source = 2      # 참고할 글: [1] 어긋난 문장의 글, [2] MAIN
    against = to_evidence(doc(CORE, "main", 6), CORE)

    def correction(reason: str) -> dict:
        finding = {"claim": "정확도가 80입니다", "relation": "어긋남", "reason": reason, "evidence": against}
        return guide.make_guide(_item("맞춤 2", _turn("모순", [finding]), basis=None))["correction"]

    assert correction("논문은 73.6이라고 해서 80과 다릅니다.") == {
        "reason": "논문은 73.6이라고 해서 80과 다릅니다.", "quote": CORE, "location": "내 논문 6쪽"}
    assert correction("논문은 99.9라고 합니다.")["reason"] == ""       # 근거 글과 주장에 없는 숫자
    history = [{**_item("맞춤 2", _turn("모순", [{"claim": "c", "relation": "어긋남", "reason": "이유입니다.",
                                                "evidence": against}]), basis=None), "advice": ""}]
    history[0]["guide"] = guide.make_guide(history[0])
    report = make_report(history)
    assert "**바로잡을 부분**" in report and "이유입니다. (내 논문 6쪽)" in report
    assert report.index("**바로잡을 부분**") < report.index("**답변 틀**")
