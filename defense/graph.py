"""질문 -> 답변 -> 근거 검색 -> 근거 확인 -> 판정 -> 재질문 흐름 (LangGraph)."""
import time
from typing import TypedDict

import requests
from langchain_core.documents import Document
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from openai import OpenAIError

from . import judge, questions
from .config import settings
from .evidence import location, shown_reason
from .llm import LLMFormatError, log_call
from .papers import current_papers, question_paper
from .retrieval import include_table, search

MAX_RETRIES = 2         # 근거를 못 찾았을 때 다시 찾는 횟수
MAX_FOLLOW_UPS = 2      # 모순일 때 다시 묻는 횟수
MAX_BLANK_REPEATS = 1   # 확인할 주장이 없는 답변에 같은 질문을 다시 묻는 횟수
BLANK_GUIDE = "논문의 내용이나 결과를 넣어 한 문장으로 답해 주세요."
BLANK_CLOSING = "다음 질문으로 넘어갑니다. 이 질문은 보고서에 남기겠습니다."
VAGUE_GUIDE = "어떤 방법이나 이유인지 구체적으로 답해 주세요."
VAGUE_NOTE = "답변이 모호해 논문과 맞는지 확인할 수 없습니다."
FIRST_ROLES = ("main", "core")             # 처음 찾을 때 보는 글
RETRY_ROLES = ("main", "core", "extra")    # 다시 찾을 때는 추가 참고문헌까지 봅니다
MIN_MAIN_DOCS = 2       # 판정에 쓰는 글 4개 가운데 내 논문에서 꼭 넣는 수


class State(TypedDict, total=False):
    weak_points: list[dict]     # 질문 5개
    current: int                # 지금 묻는 질문 번호 (0부터)
    prompt: str                 # 화면에 보여 줄 질문이나 재질문
    answer: str
    target_id: str | None
    claims: list[dict]          # 주장, 써 본 검색어, 찾은 글, 근거가 충분한지, 대조한 결과
    more_claims: bool           # 확인하지 못하고 남긴 주장이 있는지
    findings: list[dict]        # 주장별 결과와 근거
    verdict: str
    note: str
    rechecked: bool             # 두 번째 모델이 다시 봤는지
    vague: bool | None          # '일치'인 답변이 모호한지. None이면 확인하지 않음
    retries: int
    follow_ups: int
    blank_repeats: int          # 주장이 없는 답변 때문에 다시 물은 횟수. follow_ups와 따로 셉니다
    turns: list[dict]           # 지금 질문에서 주고받은 답변과 판정
    history: list[dict]         # 끝난 질문들


def make_questions(state: State) -> dict:
    # 틀린 질문만 다시 연습할 때는 질문을 받아서 시작합니다
    weak_points = state.get("weak_points") or questions.make_questions()
    return {"weak_points": weak_points, "current": 0, "prompt": weak_points[0]["question"],
            "follow_ups": 0, "blank_repeats": 0, "turns": [], "history": []}


def ask(state: State) -> dict:
    answer = interrupt({"number": state["current"] + 1, "total": len(state["weak_points"]),
                        "question": state["prompt"], "follow_ups": state["follow_ups"],
                        "last_turn": state["turns"][-1] if state["turns"] else None,
                        "last_result": state["history"][-1] if state["history"] else None})
    return {"answer": answer, "retries": 0, "findings": [], "verdict": "", "note": "", "rechecked": False}


def _asked(state: State) -> str:
    """재질문에 대한 답도 무엇에 대한 답인지 알 수 있게 원래 질문을 함께 줍니다."""
    original = state["weak_points"][state["current"]]["question"]
    return original if state["prompt"] == original else f"{original}\n(다시 물은 말) {state['prompt']}"


def extract(state: State) -> dict:
    claims, more = judge.extract_claims(_asked(state), state["answer"])
    original = state["weak_points"][state["current"]]["question"]
    target = question_paper(original, current_papers()) if settings.source_scope else None
    return {"target_id": target.id if target else None, "more_claims": more, "vague": None, "claims": [{"claim": c["claim"], "queries": [c["query"]], "docs": [], "enough": False,
                                             "finding": None} for c in claims]}


def after_extract(state: State) -> str:
    # 주장이 없으면 찾을 것도 가릴 것도 없으므로 바로 기록합니다. 단어로 거르지 않고 주장 수만 봅니다
    return "retrieve" if state["claims"] else "record"


def _earlier_answers(state: State) -> list[Document]:
    """끝난 질문의 마지막 답변. 모든 주장이 논문과 맞는다고 확인된 답변만 기준으로 씁니다."""
    return [Document(page_content=item["turns"][-1]["answer"], metadata={
                "role": "history", "title": f"{i}번 질문에 한 답변", "chunk_id": f"answer-{i}"})
            for i, item in enumerate(state["history"], 1) if item["turns"][-1]["verdict"] == judge.SUPPORTED and not item["turns"][-1]["partial"]]


def _pick(ranked: list[Document]) -> list[Document]:
    """점수 순서로 고르되, 참고문헌만 남아 내 논문을 못 보는 일이 없게 합니다."""
    main = [d for d in ranked if d.metadata["role"] == "main"][:MIN_MAIN_DOCS]
    others = [d for d in ranked if d not in main][:settings.default_k - len(main)]
    return [d for d in ranked if d in main or d in others]


def retrieve(state: State) -> dict:
    """근거가 충분하지 않은 주장만 검색합니다."""
    # 본문 우선 모드에서도 재검색은 추가 참고문헌까지 포함한다.
    first_roles = ("main",) if settings.main_first else FIRST_ROLES
    roles = first_roles if state["retries"] == 0 else RETRY_ROLES
    target = state.get("target_id")
    if target:
        roles = RETRY_ROLES
    claims = []
    for item in state["claims"]:
        if not item["enough"]:
            start = time.perf_counter()
            scope = {"paper_id": target} if target else {}
            # 출처가 정해진 질문은 답변의 잘못된 수치나 명칭이 첫 검색을 편향시키지 않도록 한다.
            query = item["queries"][-1]
            if target and not state["retries"]:
                query = state["weak_points"][state["current"]]["question"]
            ranked = search(query, k=settings.rerank_candidates, roles=roles, **scope)
            # 한 편으로 좁힌 경우 비교군과 저자의 방법이 다른 문단에 나올 수 있다.
            if target:
                found = [doc for doc, _ in ranked if doc.metadata["paper_id"] == target][:2 * settings.default_k]
            else:
                found = _pick([doc for doc, _ in ranked])
            if settings.link_tables:
                found = include_table(found, tuple(sorted(roles)))
            log_call("검색", settings.reranker_model, time.perf_counter() - start)
            # 앞에서 찾은 글도 남겨 두고 함께 봅니다
            seen = {doc.metadata["chunk_id"] for doc in item["docs"]}
            item = {**item, "docs": item["docs"] + [d for d in found if d.metadata["chunk_id"] not in seen]}
        claims.append(item)
    return {"claims": claims}


def grade(state: State) -> dict:
    """찾은 글로 주장을 가릴 수 있는지 확인합니다."""
    earlier = [] if state.get("target_id") else _earlier_answers(state)
    question = state["weak_points"][state["current"]]["question"]
    return {"claims": [c if c["enough"] else
                       {**c, "enough": judge.has_enough_evidence(c["claim"], c["docs"] + earlier, question=question)}
                       for c in state["claims"]]}


def after_grade(state: State) -> str:
    if state["retries"] < MAX_RETRIES and not all(c["enough"] for c in state["claims"]):
        return "rewrite"
    return "judge_claims"


def rewrite(state: State) -> dict:
    # 답변 속 틀린 값이나 용어가 모든 재검색을 지배하지 않도록 질문만으로도 한 번 찾는다.
    question = state["weak_points"][state["current"]]["question"]
    use_question = settings.main_first and not state.get("target_id") and not state["retries"]
    claims = []
    for item in state["claims"]:
        if not item["enough"]:
            tried = item["queries"]
            query = question if use_question and question not in tried else judge.rewrite_query(item["claim"], tried)
            item = {**item, "queries": [*tried, query]}
        claims.append(item)
    return {"claims": claims, "retries": state["retries"] + 1}


def _check_main_paper(question: str, query: str, finding: dict) -> dict:
    """참고문헌으로 가린 주장은 내 논문에서 한 번 더 확인합니다. 같은 표가 두 글에 실린 경우가 있습니다."""
    if finding["relation"] == "없음" or finding["evidence"]["role"] in ("main", "history"):
        return finding
    start = time.perf_counter()
    docs = [doc for doc, _ in search(f"{query} {finding['evidence']['quote']}", k=settings.default_k, roles=("main",))]
    if settings.link_tables:
        docs = include_table(docs, ("main",))
    log_call("내 논문 확인", settings.reranker_model, time.perf_counter() - start)
    in_main = judge.judge_claim(question, finding["claim"], docs)
    return in_main if in_main["relation"] != "없음" else finding


def judge_claims(state: State) -> dict:
    """근거가 충분한 주장만 대조합니다. 대조해도 가릴 수 없으면 다시 찾을 수 있게 표시합니다."""
    question = state["weak_points"][state["current"]]["question"]
    earlier = [] if state.get("target_id") else _earlier_answers(state)
    findings, claims = [], []
    for c in state["claims"]:
        target = state.get("target_id")
        if target and not c["finding"]:
            # 지정 문헌에서 충분성 검사가 수치가 다른 반증까지 버리지 않도록 직접 대조한다.
            finding = judge.judge_claim(question, c["claim"], c["docs"], scoped=True)
        else:
            docs = c["docs"] + earlier if c["enough"] else []
            if not docs and settings.link_tables and state["retries"] == MAX_RETRIES:
                # 표의 행과 열을 조합해야 하는 수치 주장은 선별 단계가 놓쳐도 마지막에 직접 대조한다.
                if any(ch.isdigit() for ch in c["claim"]):
                    docs = [d for d in c["docs"] if d.page_content.count("|") >= 4]
            finding = c["finding"] or judge.judge_claim(question, c["claim"], docs)
        if not target and not c["finding"]:
            finding = _check_main_paper(question, c["queries"][-1], finding)
        findings.append(finding)
        decided = finding["relation"] != "없음"
        claims.append({**c, "enough": decided, "finding": finding if decided else None})
    return {"claims": claims, "findings": findings, "verdict": judge.decide(findings)}


def after_judge(state: State) -> str:
    if state["verdict"] == judge.CONTRADICTION:
        return "recheck"
    if state["verdict"] == judge.SUPPORTED:
        return "check_specific"
    if state["verdict"] == judge.NO_EVIDENCE and state["claims"] and state["retries"] < MAX_RETRIES:
        return "rewrite"
    return "record"


def recheck(state: State) -> dict:
    question = state["weak_points"][state["current"]]["question"]
    findings, note = [], ""
    for f in state["findings"]:
        if f["relation"] == "어긋남" and f["evidence"]["role"] in ("main", "history") \
                and not judge.confirm_contradiction(question, f):
            f = {**f, "relation": "없음"}
            note = "두 모델의 판단이 달라 모순으로 보지 않았습니다. 근거를 직접 확인해 보세요."
        findings.append(f)
    return {"findings": findings, "verdict": judge.decide(findings), "note": note, "rechecked": True}


def check_specific(state: State) -> dict:
    """최종 판정이 '일치'일 때만, 답변이 질문에 구체적으로 답했는지 봅니다. 확인하지 못하면 원래 판정을 씁니다.
    모호하면 근거와 쪽수가 힌트가 되지 않도록 대조 결과를 지우고 '근거 없음'으로 둡니다."""
    quotes = [f["evidence"]["quote"] for f in state["findings"] if f["relation"] == "일치"]
    try:
        specific = judge.is_specific(_asked(state), state["answer"], quotes, settings.llm_model)
    except (OpenAIError, requests.RequestException, LLMFormatError):
        return {"vague": None}
    if specific:
        return {"vague": False}
    return {"vague": True, "verdict": judge.NO_EVIDENCE, "findings": []}


def _trace(state: State) -> list[str]:
    """화면의 '이렇게 확인했습니다'에 보여 줄 과정."""
    if not state["claims"]:
        return ["답변에서 확인할 주장을 찾지 못함"]
    steps = [f"답변에서 주장 {len(state['claims'])}개를 뽑음", "논문에서 관련 문장을 검색"]
    if state["retries"]:
        steps.append(f"근거가 부족해 검색어를 바꿔 {state['retries']}번 더 검색")
    if state["rechecked"]:
        steps += ["문장과 주장을 비교해 모순으로 판정", "두 번째 모델이 같은 근거로 다시 확인"]
    if state.get("vague"):
        return steps + ["질문에 구체적으로 답했는지 확인", "답변이 모호해 근거 없음으로 판정"]
    if not state["rechecked"] or state["verdict"] != judge.CONTRADICTION:
        steps.append(f"{state['verdict']}으로 판정" if state["verdict"] == judge.NO_EVIDENCE
                     else f"문장과 주장을 비교해 {state['verdict']}로 판정")
    if state.get("vague") is False:
        steps.append("질문에 구체적으로 답했는지 확인")
    return steps


def record(state: State) -> dict:
    no_claim, vague = not state["claims"], bool(state.get("vague"))
    repeats_left = state.get("blank_repeats", 0) < MAX_BLANK_REPEATS
    if no_claim:        # 정답이나 쪽수 힌트 없이 다시 답하는 방법만 알립니다
        note = BLANK_GUIDE if repeats_left else BLANK_CLOSING
    elif vague:         # 모호한 답변도 같은 횟수 안에서 한 번만 다시 묻습니다
        note = VAGUE_GUIDE if repeats_left else VAGUE_NOTE
    else:
        note = state["note"]
    if state["more_claims"] and not vague:     # 모호하면 대조 결과를 지웠으므로 몇 가지를 확인했는지 말하지 않습니다
        note = f"{note} 답변에 확인할 내용이 많아 중요한 {judge.MAX_CLAIMS}가지만 확인했습니다.".strip()
    turn = {"prompt": state["prompt"], "answer": state["answer"], "verdict": state["verdict"] or judge.NO_EVIDENCE,
            "findings": state["findings"], "note": note, "partial": state["more_claims"], "trace": _trace(state),
            "no_claim": no_claim, "vague": vague}
    return {"turns": state["turns"] + [turn], "verdict": turn["verdict"]}


def after_record(state: State) -> str:
    if state["turns"][-1]["no_claim"] or state["turns"][-1].get("vague"):
        return "repeat" if state.get("blank_repeats", 0) < MAX_BLANK_REPEATS else "next_question"
    # 모순은 최대 2회, 참고문헌과만 다르면 이유를 한 번만 묻습니다
    limit = {judge.CONTRADICTION: MAX_FOLLOW_UPS, judge.REFERENCE_DIFFERS: 1}.get(state["verdict"], 0)
    return "follow_up" if state["follow_ups"] < limit else "next_question"


def repeat(state: State) -> dict:
    """확인할 내용이 없으면 같은 말(모순 재질문 중이었다면 그 재질문)을 다시 묻습니다. follow_ups는 바꾸지 않습니다.
    모호한 답변에는 원래 질문을 다시 묻습니다. 재질문에는 논문 쪽수와 원문이 들어 있어 힌트가 되기 때문입니다."""
    update = {"blank_repeats": state.get("blank_repeats", 0) + 1}
    if state["turns"][-1].get("vague"):
        update["prompt"] = state["weak_points"][state["current"]]["question"]
    return update


def follow_up(state: State) -> dict:
    """재질문의 쪽수와 인용문은 코드가 붙입니다."""
    against = [f for f in state["findings"] if f["relation"] == "어긋남"]
    if state["verdict"] == judge.CONTRADICTION:     # 참고문헌보다 내 논문·앞선 답변과의 모순을 먼저 묻습니다
        against = [f for f in against if f["evidence"]["role"] in ("main", "history")]
    finding = against[0]
    where, quote = location(finding["evidence"]), finding["evidence"]["quote"]
    if state["verdict"] == judge.CONTRADICTION:
        reason = shown_reason(finding)      # 근거 원문에 없는 값이 든 이유는 빼고 원문만 보여 줍니다
        text = f"{where}의 “{quote}”와 어긋납니다. {reason + ' ' if reason else ''}어느 쪽이 맞습니까?"
    else:
        text = f"{where}에는 “{quote}”라고 나옵니다. 답변과 다른 이유를 설명해 주시겠습니까?"
    return {"prompt": text, "follow_ups": state["follow_ups"] + 1}


def next_question(state: State) -> dict:
    point = state["weak_points"][state["current"]]
    history = state["history"] + [{**point, "turns": state["turns"]}]
    current = state["current"] + 1
    update = {"history": history, "current": current, "follow_ups": 0, "blank_repeats": 0, "turns": []}
    if current < len(state["weak_points"]):
        update["prompt"] = state["weak_points"][current]["question"]
    return update


def after_next(state: State) -> str:
    return "ask" if state["current"] < len(state["weak_points"]) else "write_advice"


def write_advice(state: State) -> dict:
    """보고서의 '이렇게 답하세요'를 만듭니다."""
    return {"history": [{**item, "advice": judge.make_advice(item["question"], item["turns"])}
                        for item in state["history"]]}


def restart_question(graph, config: dict, number: int) -> None:
    """지금 묻는 질문이나 방금 끝난 질문을 처음부터 다시 묻습니다."""
    state = graph.get_state(config).values
    current = number - 1
    if current not in (state["current"], state["current"] - 1) or not 0 <= current < len(state["weak_points"]):
        raise ValueError("지금 질문이나 방금 끝난 질문만 다시 할 수 있습니다.")
    graph.update_state(config, {"current": current, "history": state["history"][:current], "turns": [],
                                "follow_ups": 0, "blank_repeats": 0, "prompt": state["weak_points"][current]["question"]},
                       as_node="next_question")
    graph.invoke(None, config)


def build_graph(checkpointer=None):
    graph = StateGraph(State)
    for node in (make_questions, ask, extract, retrieve, grade, rewrite, judge_claims, recheck, check_specific, record,
                 repeat, follow_up,
                 next_question, write_advice):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "make_questions")
    graph.add_edge("make_questions", "ask")
    graph.add_edge("ask", "extract")
    graph.add_conditional_edges("extract", after_extract, ["retrieve", "record"])
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges("grade", after_grade, ["rewrite", "judge_claims"])
    graph.add_edge("rewrite", "retrieve")
    graph.add_conditional_edges("judge_claims", after_judge, ["recheck", "check_specific", "rewrite", "record"])
    graph.add_edge("recheck", "record")
    graph.add_edge("check_specific", "record")
    graph.add_conditional_edges("record", after_record, ["repeat", "follow_up", "next_question"])
    graph.add_edge("repeat", "ask")
    graph.add_edge("follow_up", "ask")
    graph.add_conditional_edges("next_question", after_next, ["ask", "write_advice"])
    graph.add_edge("write_advice", END)
    return graph.compile(checkpointer=checkpointer or InMemorySaver())


def run_config(session_id: str) -> dict:
    # 답변 한 번에 거치는 단계는 최대 20개쯤이지만 여유를 둡니다
    return {"configurable": {"thread_id": session_id}, "recursion_limit": 50}
