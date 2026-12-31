"""질문 만들기. 가짜 모델로 지시문 규칙과 같은 근거 문장을 다시 쓰는 질문을 버리는지 봅니다."""
from test_graph import CORE, MAIN, doc

from defense import questions

INSTRUCTIONS = {kind: instruction for kind, _, instruction, _ in questions.QUESTION_TYPES}
REASON = "We keep both features because removing them causes the performance to drop dramatically."


def _fake(monkeypatch, drafts: list[questions.Draft], texts: tuple[str, ...] = (MAIN, CORE)) -> list[str]:
    asked = []

    def call(*a, **v):
        asked.append(v["instruction"])
        return drafts.pop(0)

    monkeypatch.setattr(questions, "call_json", call)
    monkeypatch.setattr(questions, "search", lambda *a, **k: [(doc(text, "main", n), 1.0) for n, text in enumerate(texts, 1)])
    return asked


def test_prompt_rules():
    system = questions.prompt.messages[0].prompt.template
    assert '"예/아니오"로 답할 수 있는 질문은 만들지 말고 무엇, 왜, 어떻게로' in system
    assert INSTRUCTIONS["방법 선택"] == "저자가 자기 시스템에 쓴 방법 중, 논문에 이유가 적혀 있는 것을 골라 왜 그렇게 했는지 물으세요."
    assert "기존 방식이나 다른 연구의 단점은 묻지 않습니다" in INSTRUCTIONS["한계"]


def test_question_reusing_an_earlier_quote_is_regenerated(monkeypatch):
    draft = questions.Draft
    drafts = [draft(question="기여는 무엇입니까?", source=1, quote=MAIN),
              # 같은 문장을 띄어쓰기만 바꿔 다시 쓰면 버리고, 다른 문장으로 다시 만든 질문을 씁니다
              draft(question="왜 골랐습니까?", source=1, quote="  Removing both  features causes the performance to drop dramatically."),
              draft(question="왜 두 특징을 남겼습니까?", source=1, quote=REASON)]
    drafts += [draft(question=f"질문 {i}", source=1, quote=quote) for i, quote in enumerate([MAIN, REASON, MAIN] * 3)]
    asked = _fake(monkeypatch, drafts, texts=(MAIN, REASON))
    made = questions.make_questions()
    assert [m["question"] for m in made[:2]] == ["기여는 무엇입니까?", "왜 두 특징을 남겼습니까?"]
    assert [m["basis"]["quote"] for m in made[:2]] == [MAIN, REASON]
    # 두 문장을 이미 썼으므로 나머지 세 유형은 재생성을 다 써도 예비 질문으로 갑니다
    assert [m["basis"] for m in made[2:]] == [None, None, None]
    assert [m["question"] for m in made[2:]] == [fallback for *_, fallback in questions.QUESTION_TYPES[2:]]
    # 처음 문장에는 이유 표현도 없어, 다시 만들 때 그 문장을 피하라는 말이 붙습니다
    assert [a.split("\n")[0] for a in asked].count(INSTRUCTIONS["방법 선택"]) == 2 and not drafts


def test_quotes_are_shared_only_within_one_set_of_questions(monkeypatch):
    draft = questions.Draft
    _fake(monkeypatch, [draft(question="왜 골랐습니까?", source=1, quote=REASON)] * 2, texts=(REASON,))
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["basis"]["quote"] == REASON
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["basis"]["quote"] == REASON


def test_question_breaking_the_format_is_regenerated(monkeypatch):
    draft = questions.Draft
    broken = ["시스템의 추상화가 명시적 언급에만 의존한다는 한계가 있습니까?",       # 예/아니오
              "왜 RL-RNN-SEQ가 RL-RNN보다 성능이 낮은가?",                         # ~니까?로 끝나지 않음
              "검색 효과가 어떻게 변하는지 설명해 주실 수 있습니까?",               # 부탁하는 꼴의 예/아니오
              "규칙을 금지했을 때 성능이 10.5% 감소한 이유는 무엇입니까?"]          # 결과 숫자
    _fake(monkeypatch, [draft(question=q, source=1, quote=MAIN) for q in broken[:3]])
    assert questions.make_question("한계", "q", "지시", "예비 질문")["basis"] is None
    _fake(monkeypatch, [draft(question=broken[3], source=1, quote=MAIN),
                        # 다시 만들 때는 근거 후보의 순서가 한 칸 돌아 MAIN이 2번입니다
                        draft(question="이 결과를 어떻게 확인할 수 있습니까?", source=2, quote=MAIN)])
    assert questions.make_question("맞춤 1", "q", "지시", "예비 질문")["question"] == "이 결과를 어떻게 확인할 수 있습니까?"


def test_table_row_is_not_a_basis(monkeypatch):
    row = "| Proread SyntProx | IR | BiDAF |\n| --- | --- | --- |\n| 68.1 61.9 | 63.8 | 58.7 |"    # 모델이 보는 표의 모양
    monkeypatch.setattr(questions, "call_json", lambda *a, **v: questions.Draft(question="왜 낮습니까?", source=1, quote=row))
    monkeypatch.setattr(questions, "search", lambda *a, **k: [(doc(row, "main", 62), 1.0)])
    assert questions.make_question("맞춤 2", "q", "지시", "예비 질문")["basis"] is None
    assert not questions._breaks_rules("왜 낮습니까?", "We use beam search and/or sampling.")


def test_method_question_without_why_is_regenerated(monkeypatch):
    draft = questions.Draft
    _fake(monkeypatch, [draft(question="두 특징은 어떤 구조를 씁니까?", source=1, quote=REASON),
                        # 다시 만들 때는 근거 후보의 순서가 한 칸 돌아 REASON이 2번입니다
                        draft(question="두 특징을 함께 쓴 이유는 무엇입니까?", source=2, quote=REASON)], texts=(REASON, MAIN))
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["question"] == "두 특징을 함께 쓴 이유는 무엇입니까?"
    _fake(monkeypatch, [draft(question="왜 두 특징을 함께 썼습니까?", source=1, quote=REASON)], texts=(REASON,))
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["basis"]["quote"] == REASON
    # 다른 유형에는 "왜"나 "이유"를 요구하지 않습니다
    _fake(monkeypatch, [draft(question="이 연구가 새로 해낸 것은 무엇입니까?", source=1, quote=MAIN)])
    assert questions.make_question("연구 기여", "q", "지시", "예비 질문")["basis"]["quote"] == MAIN


def test_method_question_needs_a_reason_written_in_its_quote(monkeypatch):
    draft = questions.Draft
    # MAIN에는 because, in order to 같은 이유 표현이 없어 "왜"를 물어도 다시 만듭니다
    _fake(monkeypatch, [draft(question="왜 두 특징을 뺐습니까?", source=1, quote=MAIN),
                        draft(question="왜 두 특징을 남겼습니까?", source=1, quote=REASON)], texts=(MAIN, REASON))
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["basis"]["quote"] == REASON
    _fake(monkeypatch, [draft(question="왜 두 특징을 뺐습니까?", source=1, quote=MAIN)] * 3, texts=(MAIN,))
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["basis"] is None
    # 다른 유형은 근거 문장에 이유 표현이 없어도 씁니다
    _fake(monkeypatch, [draft(question="왜 두 특징을 빼면 성능이 떨어집니까?", source=1, quote=MAIN)], texts=(MAIN,))
    assert questions.make_question("맞춤 1", "q", "지시", "예비 질문")["basis"]["quote"] == MAIN


def test_reason_expressions():
    for quote in ("We use it because it is fast.", "In order to handle free-form answers, we combine two models.",
                  "This is motivated by the observation that ...", "We add a copy layer so that rare words survive.",
                  "To address this problem, we ...", "Due to the cost, we keep it small."):
        assert questions._GIVES_REASON.search(quote), quote
    assert not questions._GIVES_REASON.search("Some features also rely on linguistic tools such as dependency parsing.")
    assert not questions._GIVES_REASON.search("We thusly ...")      # 단어 안에 든 것은 보지 않습니다


def test_more_reason_words_with_their_forms():
    for word in ("alleviate", "alleviates", "alleviated", "alleviating", "avoid", "avoids", "avoided", "avoiding",
                 "enable", "enables", "enabled", "enabling", "allow", "allows", "allowed", "allowing"):
        assert questions._GIVES_REASON.search(f"Dense embeddings {word} sparsity."), word
    for word in ("allowance", "enablement", "unavoidable"):
        assert not questions._GIVES_REASON.search(f"The {word} is small."), word


def test_retry_names_the_quote_without_a_reason(monkeypatch):
    draft = questions.Draft
    asked = _fake(monkeypatch, [draft(question="왜 두 특징을 뺐습니까?", source=1, quote=MAIN),
                                draft(question="왜 두 특징을 남겼습니까?", source=1, quote=REASON)], texts=(MAIN, REASON))
    assert questions.make_question("방법 선택", "q", "지시", "예비 질문")["basis"]["quote"] == REASON
    assert asked[0] == "지시"
    assert asked[1] == f'지시\n- 방금 쓴 근거 문장 말고, 이유가 적힌 다른 문장을 고르세요: "{MAIN}"'
    # 다른 이유로 버린 경우와 다른 유형에는 알리지 않습니다
    asked = _fake(monkeypatch, [draft(question="왜 뺐습니까", source=1, quote=REASON),
                                draft(question="왜 두 특징을 남겼습니까?", source=2, quote=REASON)], texts=(REASON, MAIN))
    questions.make_question("방법 선택", "q", "지시", "예비 질문")
    assert asked == ["지시", "지시"]
    asked = _fake(monkeypatch, [draft(question="성능은 어떻게 바뀝니까", source=1, quote=MAIN),
                                draft(question="성능은 어떻게 바뀝니까?", source=1, quote=MAIN)], texts=(REASON, MAIN))
    questions.make_question("맞춤 1", "q", "지시", "예비 질문")
    assert asked == ["지시", "지시"]
