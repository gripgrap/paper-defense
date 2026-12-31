from dataclasses import replace

import pytest
from langchain_core.documents import Document

from defense import graph, judge, retrieval
from defense.papers import Paper, question_paper

MAIN = Paper("m", "River Ecology", "River(2020)", "main")
REF = Paper("r", "Orchid Field Study", "Orchid(2019)", "extra")


def chunk(paper, text, key):
    return Document(page_content=text, metadata={"paper_id": paper.id, "role": paper.role, "chunk_id": key})


@pytest.mark.parametrize("question, expected", [
    ("Orchid 원 논문은 표본이 몇 개인가요?", REF),
    ("Orchid Field Study의 표본은?", REF),
    ("학위논문 실험에 쓰인 변수는?", MAIN),
    ("2019년 원 논문의 결과는?", None),
    ("River(2020)와 Orchid(2019)를 비교하세요.", None),
    ("어떤 샘플을 분석했나요?", None),
])
def test_question_paper(question, expected):
    assert question_paper(question, [MAIN, REF]) == expected


def test_ambiguous_reference():
    other = replace(REF, id="b", cite="Orchid(2018)")
    assert question_paper("Orchid 원 논문의 결과는?", [REF, other]) is None
    assert question_paper("2019년 Orchid 원 논문의 결과는?", [REF, other]) == REF


def test_scoped_search_does_not_switch_paper_on_retry(monkeypatch):
    monkeypatch.setattr(graph, "settings", replace(graph.settings, main_first=True, link_tables=False))
    ref = chunk(REF, "Reference study", "r1")
    main = chunk(MAIN, "Different experiment", "m1")
    monkeypatch.setattr(graph, "log_call", lambda *args: None)

    def search(query, k, roles, paper_id):
        assert query == ("Orchid(2019)" if retries == 0 else "first")
        assert paper_id == REF.id and "extra" in roles
        return [(main, 1), (ref, 0.8)]

    monkeypatch.setattr(graph, "search", search)
    claim = dict(queries=["first"], docs=[], enough=False, claim="text", finding=None)
    state = dict(target_id=REF.id, claims=[claim], weak_points=[{"question": "Orchid(2019)"}], current=0)
    for retries in (0, 1, 2):
        state.update(graph.retrieve(dict(state, retries=retries)))
        assert state["claims"][0]["docs"] == [ref]

    def decide(question, claim, docs, *, scoped):
        assert scoped and docs == [ref]
        return dict(relation="어긋남", evidence=ref.metadata)

    monkeypatch.setattr(judge, "judge_claim", decide)
    monkeypatch.setattr(graph, "_check_main_paper", lambda *a: pytest.fail("출처 변경"))
    assert graph.judge_claims(state)["verdict"] == judge.REFERENCE_DIFFERS


def test_table_link_is_local_unique_and_not_repeated(monkeypatch):
    paragraph = chunk(MAIN, "See Table 7.1 for details.", "m1")
    table = chunk(MAIN, "Table 7.1: Values\n|a|b|\n|1|2|", "m2")
    unrelated = chunk(REF, table.page_content, "r1")
    docs = [unrelated]
    monkeypatch.setattr(retrieval, "_bm25_index", lambda roles: (docs, None))
    index = retrieval._table_index
    index.cache_clear()
    try:
        roles = ("main", "extra")
        assert retrieval.include_table([paragraph], roles) == [paragraph]
        docs.append(table)
        index.cache_clear()
        assert retrieval.include_table([paragraph], roles) == [table, paragraph]
        assert retrieval.include_table([table, paragraph], roles) == [table, paragraph]
        docs.append(chunk(MAIN, table.page_content, "m3"))
        index.cache_clear()
        assert retrieval.include_table([paragraph], roles) == [paragraph]
    finally:
        index.cache_clear()


def test_retry_uses_original_question_once_without_answer(monkeypatch):
    monkeypatch.setattr(graph, "settings", replace(graph.settings, main_first=True))
    monkeypatch.setattr(judge, "rewrite_query", lambda claim, tried: "another query")
    decided = dict(enough=True, queries=["keep"])
    state = dict(current=0, retries=0, weak_points=[{"question": "어떤 실험입니까?"}],
                 claims=[dict(enough=False, claim="틀린 수치", queries=["first"]), decided])
    state.update(graph.rewrite(state))
    assert state["claims"][0]["queries"] == ["first", "어떤 실험입니까?"]
    assert state["claims"][1] is decided
    assert graph.rewrite(state)["claims"][0]["queries"][-1] == "another query"


@pytest.mark.parametrize("claim, retries, enabled, expected", [
    ("약 12% 증가", 2, True, 1),
    ("약 12% 증가", 1, True, 0),
    ("증가", 2, True, 0),
    ("약 12% 증가", 2, False, 0),
])
def test_final_table_check_requires_numeric_claim(monkeypatch, claim, retries, enabled, expected):
    monkeypatch.setattr(graph, "settings", replace(graph.settings, link_tables=enabled))
    docs = [chunk(MAIN, "other", "a"), chunk(MAIN, "|term|value|\n|gain|4%|", "b")]

    def check(question, text, evidence):
        assert evidence == (docs[1:] if expected else [])
        return {"relation": "없음", "evidence": None}

    monkeypatch.setattr(judge, "judge_claim", check)
    item = dict(claim=claim, queries=["q"], docs=docs, enough=False, finding=None)
    state = dict(weak_points=[{"question": "변화는?"}], current=0, retries=retries, claims=[item], history=[])
    assert graph.judge_claims(state)["verdict"] == judge.NO_EVIDENCE
