"""보고서의 '이렇게 답하세요', 답변 틀, 답변에 쓸 논문 문장을 만듭니다.

심문 중에 보이면 정답 힌트가 되므로 보고서에만 넣습니다. 결과 화면을 빨리 열도록, 모델이 문장을 고르는 일은
한 질문에서 '일치'가 아닌 판정이 처음 나올 때 뒤에서 시작해 두고(Prefetch), 보고서를 열 때 최종 판정으로 마무리합니다.
'이렇게 답하세요'와 답변 틀의 빈칸은 코드에 적어 둔 문장입니다. 모델은 참고할 글에서 문장을 고르고 번역만 하며,
고른 문장이 그 글에 정말 있는지, 번역에 원문에 없는 숫자가 들어가지 않았는지 코드가 확인합니다.
"""
import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor

import requests

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from openai import OpenAIError
from pydantic import BaseModel, Field

from .config import settings
from .evidence import find_quote, format_docs, location, quote_exists, shown_reason, to_evidence
from .judge import NO_EVIDENCE, CONTRADICTION, _numbers
from .llm import LLMFormatError, call_json
from .page_image import exponents_on
from .papers import current_papers
from .questions import QUESTION_TYPES
from .report import FIRST_TRY, report_items
from .retrieval import previous_chunk, search, stored_chunk

MAX_SENTENCES = 3
SEARCH_DOCS = 4         # basis의 인용문으로 내 논문에서 더 찾아 넣는 글 수
WORKERS = 2             # 보고서를 열 때 남은 질문은 두 개씩 동시에 부릅니다
MODEL_ERRORS = (OpenAIError, requests.RequestException, LLMFormatError)
CORRECT_FIRST = "먼저 틀린 부분을 바로잡으세요."
_CUT = re.compile(r"[a-z]")      # 영어 소문자로 시작하는 인용문은 문장 중간부터 잘린 것으로 봅니다

# 질문 유형별 '이렇게 답하세요'와 답변 틀의 빈칸. 모델이 바꾸지 않습니다
TIPS = {
    "연구 기여": ["이전 연구에 없던 것이 무엇인지 먼저 말하세요.", "직접 만들거나 밝혀낸 것을 구체적으로 말하세요.",
              "그것을 보여 주는 결과를 하나 대세요."],
    "방법 선택": ["무엇을 해결하려고 이 방법을 썼는지 말하세요.", "다른 방법과 비교해 고른 이유를 말하세요.",
              "그 선택이 맞았다는 결과나 남은 약점을 말하세요."],
    "한계": ["한계가 있다는 것을 먼저 인정하세요.", "그 한계가 결과에 어떤 영향을 주는지 말하세요.", "앞으로 어떻게 보완할지 말하세요."],
    "맞춤 1": ["질문이 가리키는 결과나 사례를 먼저 정확히 말하세요.", "그 결과가 무엇을 뜻하는지 설명하세요.",
             "논문에서 확인한 것과 추측을 나눠 말하세요."],
    "맞춤 2": ["비교한 결과와 차이를 숫자로 먼저 말하세요.", "비교 조건이 같은지, 다르면 무엇이 다른지 말하세요.",
             "논문에 이유가 없으면 추측이라고 밝히세요."],
}
BLANKS = {
    "연구 기여": ["[이전 연구와 다른 점]", "[이를 보여 주는 결과]"],
    "방법 선택": ["[이 방법을 고른 이유]", "[다른 방법과 비교한 결과]"],
    "한계": ["[이 한계가 결과에 준 영향]", "[보완할 방법]"],
    "맞춤 1": ["[이 결과가 뜻하는 것]", "[더 확인할 점]"],
    "맞춤 2": ["[비교 조건의 차이]", "[차이가 난 이유, 추측이면 추측이라고 말하기]"],
}
DEFAULT_KIND = "맞춤 1"     # 다시 연습하기 등으로 유형을 알 수 없을 때
_QUERIES = {kind: query for kind, query, _, _ in QUESTION_TYPES}


class Sentence(BaseModel):
    source: int
    quote: str
    meaning: str = ""


class Picks(BaseModel):
    sentences: list[Sentence] = Field(default_factory=list, max_length=8)


pick_prompt = ChatPromptTemplate.from_messages([
    ("system", """졸업 논문 심사를 준비하는 학생이 [질문]에 답할 때 쓸 문장을 [참고할 글]에서 고르세요.
- 질문에 답하는 데 직접 필요한 문장만 1~3개 고르세요.
- source는 글 번호, quote는 그 글에서 한 글자도 바꾸지 않고 옮긴 문장입니다.
- meaning은 quote의 한국어 번역만 씁니다. 심사장에서 그대로 말할 수 있게 "~습니다"로 끝내세요.
- meaning에 설명, 이유, 다른 문장의 내용을 더하지 마세요.
- 숫자와 단위는 원문 표기 그대로 쓰세요. 예를 들어 127k는 127k로 씁니다.
- likely, possibly, probably 등 추정 표현은 가능성이나 추정으로 명시하세요.
- 원문보다 강한 말로 바꾸지 말고, 원문에 없는 주어를 넣지 마세요.
- 문장에 "the system", "this model"처럼만 적혀 있으면 이름을 추측해 넣지 말고 그대로 옮기세요.
- [참고할 글]에는 무엇에 대한 설명인지 알 수 있게 바로 앞 조각이 함께 들어 있습니다.{must}
- 이 JSON만 출력하세요: {{"sentences": [{{"source": 1, "quote": "원문 문장", "meaning": "번역입니다."}}]}}"""),
    ("human", "[질문]\n{question}\n\n[참고할 글]\n{context}"),
])


def _as_doc(evidence: dict) -> Document:
    """근거 기록에는 절 번호가 없어서 색인에 저장된 조각을 다시 찾아 씁니다."""
    return stored_chunk(evidence["chunk_id"], evidence["role"]) or Document(
        page_content=evidence["text"], metadata={"role": evidence["role"], "title": evidence["title"], "page": evidence["page"],
                                                 "paper_id": evidence.get("paper_id", ""), "chunk_id": evidence["chunk_id"]})


def _against(item: dict) -> dict | None:
    """마지막 답변이 모순이면, 그 판정을 이끈 finding."""
    answered = [t for t in item["turns"] if not t.get("no_claim")]
    if not answered or answered[-1]["verdict"] != CONTRADICTION:
        return None
    return next((f for f in answered[-1]["findings"]
                 if f["relation"] == "어긋남" and f["evidence"]["role"] in ("main", "core", "extra")), None)


def _correction(finding: dict) -> dict:
    """'바로잡을 부분'. 판정 때 모델이 쓴 이유를 그대로 쓰되, 근거 문장과 주장에 없는 값이 있으면 원문만 보여 줍니다."""
    evidence = finding["evidence"]
    return {"reason": shown_reason(finding), "quote": evidence["quote"], "location": location(evidence)}


def _lost_numbers(evidence: dict) -> frozenset[str]:
    """근거가 있는 PDF 쪽에서 지수가 붙어 읽힌 숫자. 2²⁴가 글자로는 224로 남습니다."""
    paper = next((p for p in current_papers() if p.id == evidence.get("paper_id")), None)
    if paper is None or not evidence.get("page"):
        return frozenset()
    path = settings.papers_dir / paper.filename
    if not path.is_file():
        return frozenset()
    return exponents_on(str(path), evidence["page"] + paper.page_offset - 1, path.stat().st_mtime)


def _lost_uncertainty(quote: str, meaning: str) -> bool:
    uncertain = re.search(r"\b(?:likely|possibly|probably|perhaps|might)\b", quote, re.I)
    return bool(uncertain and not re.search(r"가능성|추정|아마|수 있|보입니다|것 같|예상", meaning))


def _reference_docs(item: dict, against: dict | None) -> list[Document]:
    """질문의 근거 글, 어긋난 근거의 글, 내 논문에서 더 찾은 글. 글마다 바로 앞 조각을 앞에 붙이고, 같은 글은 한 번만 넣습니다."""
    basis = item.get("basis")
    found = [_as_doc(e) for e in (against, basis) if e]
    query = basis["quote"] if basis else _QUERIES.get(item["kind"], item["question"])
    found += [doc for doc, _ in search(query, k=SEARCH_DOCS, roles=("main",))]
    unique = {}
    for doc in found:
        before = previous_chunk(doc)
        for d in ([before] if before else []) + [doc]:
            unique.setdefault(d.metadata["chunk_id"], d)
    return list(unique.values())


def _sentence(evidence: dict, meaning: str = "") -> dict:
    where = "논문" if evidence["role"] == "main" else f"참고문헌 {evidence['title']}"
    return {"quote": evidence["quote"], "location": location(evidence), "meaning": meaning,
            "where": where, "page": evidence["page"]}


def pick_sentences(item: dict) -> dict:
    """모델이 답변에 쓸 문장을 고르고, 코드가 그 글에 없거나 잘린 문장과 숫자가 틀린 번역을 거릅니다.
    item은 그때까지의 답변이 든 질문 하나입니다. 모델 오류는 그대로 올립니다."""
    finding = _against(item)
    against = finding["evidence"] if finding else None
    docs = _reference_docs(item, against)
    must = f"\n- 아래 문장을 그대로 첫 번째로 고르세요: {against['quote']}" if against else ""
    picks = call_json("답변에 쓸 문장", settings.llm_model, pick_prompt, Picks,
                      must=must, question=item["question"], context=format_docs(docs)).sentences
    chosen, seen, dropped = [], set(), []
    for s in picks:
        if _CUT.match(s.quote.strip()):
            dropped.append({"text": s.quote, "reason": "문장 중간부터 잘림"})
            continue
        if not 1 <= s.source <= len(docs) or not quote_exists(s.quote, docs[s.source - 1]):
            dropped.append({"text": s.quote, "reason": "인용문이 그 글에 없음"})
            continue
        evidence = to_evidence(docs[s.source - 1], s.quote)
        if evidence["quote"] in seen:
            continue
        seen.add(evidence["quote"])
        meaning = s.meaning.strip()
        if meaning and _lost_uncertainty(evidence["quote"], meaning):
            dropped.append({"text": meaning, "reason": "원문의 추정 표현 누락"})
            meaning = ""
        if _numbers(meaning) - _numbers(evidence["quote"]):     # 번역에 원문에 없는 숫자가 있으면 뜻만 뺍니다
            dropped.append({"text": meaning, "reason": "뜻에 원문에 없는 숫자"})
            meaning = ""
        elif _numbers(meaning) & _lost_numbers(evidence):
            dropped.append({"text": meaning, "reason": "PDF에서 지수가 붙어 읽힌 숫자"})
            meaning = ""
        chosen.append(_sentence(evidence, meaning))
    return {"sentences": chosen, "dropped": dropped}


def _frame(sentences: list[dict], kind: str) -> list[dict]:
    """'논문 N쪽에서 밝힌 내용입니다.' + 번역 + 유형별 빈칸. 쪽이 다르면 쪽마다 나눕니다. 번역이 없으면 빈 목록입니다."""
    groups: dict[tuple[str, int], list[str]] = {}
    for s in sentences:
        if s["meaning"]:
            groups.setdefault((s["where"], s["page"]), []).append(s["meaning"])
    if not groups:
        return []
    parts = []
    for (where, page), meanings in groups.items():
        parts.append({"text": f"{where} {page}쪽에서 밝힌 내용입니다. {' '.join(meanings)}", "blank": False})
    parts += [{"text": blank, "blank": True} for blank in BLANKS[kind]]
    return parts


def finish_guide(item: dict, picked: dict | None) -> dict:
    """끝난 질문의 최종 판정으로 마무리합니다. 바로잡을 부분과 어긋난 근거 문장은 코드가 붙입니다.
    picked가 None이면(문장을 고르지 못함) 질문을 만들 때 쓴 문장을 보여 줍니다."""
    kind = item["kind"] if item["kind"] in TIPS else DEFAULT_KIND
    # 질문 자체에도 출처가 없으면 관련 검색 결과를 답변 근거처럼 제시하지 않는다.
    last = next((t for t in reversed(item["turns"]) if not t.get("no_claim")), item["turns"][-1])
    if not item.get("basis") and last["verdict"] == NO_EVIDENCE and not last.get("no_claim"):
        return {"tips": ["제출한 자료에서 확인된 사실과 확인되지 않은 주장을 구분하세요.",
                         "주장을 뒷받침하는 자료가 있다면 출처와 쪽수를 준비하세요."],
                "correction": None, "frame": [], "sentences": [], "dropped": []}
    finding = _against(item)
    against = finding["evidence"] if finding else None
    chosen = list(picked["sentences"]) if picked else []
    if against:     # 어긋난 근거 문장은 모델이 고르지 않았어도 맨 앞에 둡니다
        first = [c for c in chosen if find_quote(c["quote"], against["quote"]) or find_quote(against["quote"], c["quote"])]
        chosen = (first or [_sentence(against)]) + [c for c in chosen if c not in first]
    sentences = chosen[:MAX_SENTENCES + (1 if against else 0)]
    if not sentences and item.get("basis"):     # 고른 문장이 모두 버려지면 질문을 만들 때 쓴 문장을 보여 줍니다
        sentences = [_sentence(item["basis"])]
    return {"tips": ([CORRECT_FIRST] if finding else []) + TIPS[kind], "correction": _correction(finding) if finding else None,
            "frame": _frame(sentences, kind), "sentences": sentences, "dropped": picked["dropped"] if picked else []}


def make_guide(item: dict) -> dict:
    """item은 끝난 질문 하나(history의 항목)입니다."""
    try:
        picked = pick_sentences(item)
    except LLMFormatError:      # 형식이 두 번 틀려도 보고서는 나와야 하므로 basis로 대신합니다
        picked = None
    return finish_guide(item, picked)


class Prefetch:
    """심문 중에 답변에 쓸 문장을 뒤에서 미리 고릅니다. 한 번에 하나씩, (심문, 질문 번호)마다 한 번만 부릅니다.
    결과는 여기에만 두고 심문 상태에는 넣지 않으므로 심문 중 화면과 응답에는 나오지 않습니다."""

    def __init__(self) -> None:
        self._jobs: dict[tuple[str, int], Future] = {}
        self._lock = threading.Lock()
        self._pool: ThreadPoolExecutor | None = None

    def start(self, session_id: str, number: int, item: dict) -> None:
        with self._lock:
            if (session_id, number) in self._jobs:
                return
            if self._pool is None:      # 서버를 끈 뒤 테스트처럼 다시 쓰는 경우에도 새로 만듭니다
                self._pool = ThreadPoolExecutor(1, thread_name_prefix="guide")
            self._jobs[(session_id, number)] = self._pool.submit(pick_sentences, item)

    def take(self, session_id: str) -> dict[int, Future]:
        """보고서를 열 때 이 심문의 일을 넘겨받습니다. 넘긴 뒤에는 다시 부르지 않도록 지웁니다."""
        with self._lock:
            keys = [k for k in self._jobs if k[0] == session_id]
            return {number: self._jobs.pop((sid, number)) for sid, number in keys}

    def forget(self, session_id: str, number: int) -> None:
        """질문을 처음부터 다시 하면 앞의 답변으로 고른 문장은 쓰지 않습니다. 만드는 중이면 결과만 버립니다."""
        with self._lock:
            job = self._jobs.pop((session_id, number), None)
        if job:
            job.cancel()

    def drop_waiting(self, keep: str = "") -> None:
        """새 심문을 시작하면 다른 심문의 아직 시작하지 않은 일은 미룹니다. 그 보고서를 열 때 만듭니다."""
        with self._lock:
            for (session_id, _), job in self._jobs.items():
                if session_id != keep:
                    job.cancel()

    def close(self, wait: bool = False) -> None:
        """서버를 끌 때 기다리는 일은 버립니다. 만드는 중인 하나는 결과만 버려집니다."""
        with self._lock:
            pool, self._pool = self._pool, None
            for job in self._jobs.values():
                job.cancel()
        if pool:
            pool.shutdown(wait=wait, cancel_futures=True)


def _picked(item: dict, job: Future | None) -> dict | None:
    """뒤에서 만든 것이 있으면 그것만 기다려 씁니다. 시작하지 않았거나 실패했으면 한 번 더 만들고, 그래도 안 되면 None."""
    if job is not None and not job.cancel():        # 만드는 중이거나 끝난 일
        try:
            return job.result()
        except Exception:       # 뒤에서 난 오류는 알릴 곳이 없으므로 여기서 다시 만듭니다. 다시 만들 때의 예상 밖 오류는 그대로 올립니다
            pass
    try:
        return pick_sentences(item)
    except MODEL_ERRORS:
        return None


def add_guides(history: list[dict], jobs: dict[int, Future] | None = None) -> list[dict]:
    """'처음부터 일치'가 아닌 질문 가운데 아직 없는 것만 만듭니다. jobs는 심문 중에 뒤에서 시작한 일입니다."""
    jobs = jobs or {}
    tags = {i["number"]: i["tag"] for i in report_items(history)}
    todo = [n for n, item in enumerate(history, 1) if tags[n] != FIRST_TRY and "guide" not in item]
    if not todo:
        return history
    with ThreadPoolExecutor(WORKERS) as pool:
        guides = dict(zip(todo, pool.map(lambda n: finish_guide(history[n - 1], _picked(history[n - 1], jobs.get(n))), todo)))
    return [{**item, "guide": guides[n]} if n in guides else item for n, item in enumerate(history, 1)]
