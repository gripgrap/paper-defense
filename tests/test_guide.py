"""보고서의 '이렇게 답하세요', 답변 틀, 답변에 쓸 논문 문장. 모델이 고른 문장을 코드가 걸러 내는지 봅니다."""
import threading
import time
from concurrent.futures import Future

import requests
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


def _hold_picks(monkeypatch, fake):
    """답변에 쓸 문장 고르기를 gate가 열릴 때까지 붙잡아 둡니다."""
    started, gate = threading.Event(), threading.Event()

    def call(step, *a, **v):
        if step == "답변에 쓸 문장":
            started.set()
            gate.wait(5)
        return fake.call(step, *a, **v)

    monkeypatch.setattr(guide, "call_json", call)
    return started, gate


def test_answer_does_not_wait_and_report_waits_only_for_the_running_pick(client, monkeypatch):  # noqa: F811
    fake, c = client(["어긋남", "일치"])
    started, gate = _hold_picks(monkeypatch, fake)
    s = c.post("/sessions", json={}).json()
    begin = time.perf_counter()
    first = answer(c, s["id"]).json()       # 모순: 판정 응답은 문장 고르기를 기다리지 않습니다
    assert time.perf_counter() - begin < 2 and first["turns"][0]["verdict"] == "모순"
    assert started.wait(2) and not gate.is_set()        # 응답이 온 뒤에도 뒤에서 고르는 중입니다
    answer(c, s["id"], "고친 답변")
    answer(c, s["id"], "처음부터 맞는 답")
    threading.Timer(0.3, gate.set).start()      # 결과 화면을 여는 동안 끝납니다
    report = c.get(f"/sessions/{s['id']}/report").json()
    assert [i["tag"] for i in report["to_fix"]] == ["고쳐서 일치"]
    assert report["to_fix"][0]["guide"]["sentences"][0]["quote"] == MAIN and report["to_fix"][0]["guide"]["frame"]
    c.get(f"/sessions/{s['id']}/report.pdf")
    assert fake.steps.count("답변에 쓸 문장") == 1


def test_guide_made_in_the_background_never_shows_during_the_interview(client):  # noqa: F811
    from defense import api
    fake, c = client(["어긋남", "일치"])
    s = c.post("/sessions", json={}).json()
    during = [answer(c, s["id"]).text]
    api.prefetch._jobs[(s["id"], 1)].result(5)      # 뒤에서 다 만든 뒤에도
    during += [answer(c, s["id"], "고친 답변").text, c.get(f"/sessions/{s['id']}").text]
    meaning = fake.picks.sentences[0].meaning
    assert not any(word in text for text in during for word in ("guide", "sentences", "답변 틀", "이렇게 답하세요", meaning))
    answer(c, s["id"], "x")
    assert meaning in str(c.get(f"/sessions/{s['id']}/report").json()["to_fix"][0]["guide"])


def test_failed_background_pick_is_made_again_then_falls_back(monkeypatch):
    f = Fake(monkeypatch, ["어긋남", "일치"])
    f.answer()
    state = f.answer("고친 답변")
    failed = Future()
    failed.set_exception(requests.ConnectionError("x"))
    history = guide.add_guides(state["history"], {1: failed})     # 뒤에서 실패: 한 번 더 만듭니다
    assert history[0]["guide"]["sentences"][0]["quote"] == MAIN and f.steps.count("답변에 쓸 문장") == 1
    f.picks = requests.ConnectionError("x")         # 다시 만들어도 실패하면 예비 방식(질문의 근거 문장)
    item = {**state["history"][0], "basis": BASIS}
    made = guide.add_guides([item], {1: failed})[0]["guide"]
    assert made["sentences"][0]["quote"] == CORE and made["tips"] == guide.TIPS["맞춤 1"] and f.steps.count("답변에 쓸 문장") == 2


def test_waiting_picks_are_dropped_on_new_session_and_shutdown(monkeypatch):
    f = Fake(monkeypatch, ["어긋남"])
    started, gate = _hold_picks(monkeypatch, f)
    item = {**f.graph.get_state(f.config).values["weak_points"][0], "turns": [f.answer()["turns"][-1]]}
    prefetch = guide.Prefetch()
    prefetch.start("old", 1, item)      # 만드는 중
    assert started.wait(2)
    prefetch.start("old", 2, item)      # 차례를 기다리는 중
    prefetch.start("old", 1, item)      # 같은 질문은 다시 넣지 않습니다
    prefetch.drop_waiting(keep="new")
    jobs = prefetch.take("old")
    assert jobs[2].cancelled() and not jobs[1].cancelled() and len(jobs) == 2
    prefetch.start("new", 1, item)
    prefetch.close()        # 서버를 끔: 기다리던 일은 버리고 오류 없이 끝납니다
    gate.set()
    assert jobs[1].result(5)["sentences"] and f.steps.count("답변에 쓸 문장") == 1
    prefetch.start("new", 2, item)      # 끈 뒤에 다시 써도 됩니다
    assert prefetch.take("new")[2].result(5)["sentences"]
    prefetch.close(wait=True)


def test_correction_reason_has_no_source_number(monkeypatch):
    Fake(monkeypatch, ["일치"])
    against = to_evidence(doc(CORE, "main", 6), CORE)
    finding = {"claim": "정확도가 80입니다", "relation": "어긋남", "reason": "근거 [1]은 73.6이라고 합니다.", "evidence": against}
    item = _item("맞춤 2", _turn("모순", [finding]), basis=None)
    # 글 번호 [1]의 1을 원문에 없는 숫자로 보지 않습니다
    assert guide.make_guide(item)["correction"]["reason"] == "근거는 73.6이라고 합니다."
    assert "근거는 73.6이라고 합니다. (내 논문 6쪽)" in make_report([{**item, "advice": "", "guide": guide.make_guide(item)}])


def test_correction_with_a_wrong_value_shows_only_the_quote(monkeypatch):
    Fake(monkeypatch, ["일치"])
    against = to_evidence(doc("Our dataset contains 127k questions with answers.", "main", 100),
                          "Our dataset contains 127k questions with answers.")

    def correction(reason: str) -> dict:
        finding = {"claim": "질문과 답이 5만 개입니다", "relation": "어긋남", "reason": reason, "evidence": against}
        return guide.make_guide(_item("연구 기여", _turn("모순", [finding]), basis=None))["correction"]

    assert correction("근거는 127만 개라고 합니다.")["reason"] == ""
    assert correction("근거는 12만 7천 개라고 합니다.")["reason"] == "근거는 12만 7천 개라고 합니다."

def test_uncertain_translation():
    assert guide._lost_uncertainty("Likely because of the training data.", "훈련 데이터 때문입니다.")
    assert not guide._lost_uncertainty("It might explain this.", "이것을 설명할 수 있습니다.")
    assert not guide._lost_uncertainty("We used a baseline.", "기준 모델을 썼습니다.")


def test_rehearsal_is_limited_to_default_library(monkeypatch, tmp_path):
    from dataclasses import replace

    path = tmp_path / "library.json"
    monkeypatch.setattr(questions, "settings", replace(questions.settings, rehearsal=True, library_path=path))
    items = questions.make_questions()
    assert len({item["question"] for item in items}) == 5
    assert all(item["basis"] is None for item in items)
    path.touch()
    monkeypatch.setattr(questions, "make_question", lambda *args, **kwargs: "generated")
    assert questions.make_questions() == ["generated"] * len(questions.QUESTION_TYPES)

def test_no_basis_or_evidence_does_not_suggest_unrelated_quotes():
    item = {"kind": "한계", "basis": None, "turns": [{"verdict": "근거 없음"}]}
    result = guide.finish_guide(item, {"sentences": [{"quote": "Not relevant."}]})
    assert not result["sentences"] and not result["frame"]
    assert result["tips"]
    item["turns"].append({"verdict": "근거 없음", "no_claim": True})
    assert guide.finish_guide(item, None) == result
