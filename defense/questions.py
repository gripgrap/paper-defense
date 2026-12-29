"""질문 5개를 만듭니다. 공통 질문 3개와 약점을 찾아 만드는 맞춤 질문 2개입니다."""
import re

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

from .config import settings
from .evidence import format_docs, quote_exists, to_evidence
from .llm import LLMFormatError, call_json
from .retrieval import search

MAX_REGENERATIONS = 2

# (유형, 근거를 찾을 검색어, 모델에게 줄 지시, 예비 질문)
QUESTION_TYPES = [
    ("연구 기여", "main contributions of this dissertation",
     "이 연구가 새로 해낸 것이 무엇인지 묻습니다.", "이 연구가 이전 연구와 비교해 새로 해낸 것은 무엇입니까?"),
    ("방법 선택", "why we choose this model design and features",
     "저자가 직접 쓰거나 만든 방법을 여러 방법 가운데 고른 이유를 묻습니다. 논문이 인용한 다른 연구의 방법은 묻지 않습니다.",
     "이 방법을 고른 이유는 무엇입니까?"),
    ("한계", "limitations, failure cases and future work",
     "저자가 인정한 한계나 실패한 사례를 묻습니다.", "이 연구의 가장 큰 한계는 무엇입니까?"),
    ("맞춤 1", "ablation study performance drops when features are removed",
     "실험 결과에서 설명이 더 필요한 약점을 찾아 구체적으로 묻습니다.",
     "실험에서 성능에 가장 큰 영향을 준 요소는 무엇이고, 어떻게 확인했습니까?"),
    ("맞춤 2", "our system performs worse than another system, comparison results",
     "다른 시스템보다 결과가 낮거나 비교 조건이 다른 곳을 찾아 구체적으로 묻습니다.",
     "다른 시스템과의 비교가 공정하다고 볼 수 있는 이유는 무엇입니까?"),
]

_CITATION = re.compile(r"et al\.|\([A-Z][^()]*\d{4}[a-z]?\)")     # "Huang et al.", "(Gormley and Tong, 2015)"
_AUTHOR = re.compile(r"\b(we|our|us)\b", re.IGNORECASE)


def _cites_others(quote: str) -> bool:
    """다른 연구를 인용만 하고 저자가 한 일(we, our)은 없는 문장."""
    return bool(_CITATION.search(quote)) and not _AUTHOR.search(quote)


COMMON_TOPICS = {"연구 기여": "연구 기여", "방법 선택": "방법을 고른 이유", "한계": "연구의 한계"}   # 보고서에 쓰는 이름

prompt = ChatPromptTemplate.from_messages([
    ("system", """당신은 졸업 논문 심사위원입니다. [논문]의 내용을 근거로 한국어 질문을 하나 만드세요.
- {instruction}
- 한 문장으로, 한 가지만 물으세요.
- "이 모델", "이 방법"처럼 가리키는 말 대신 논문에 나온 이름을 쓰세요.
- 모든 질문은 "~습니까?"로 끝내세요.
- 답이나 결과 숫자를 질문에 넣지 마세요. 쪽수도 쓰지 마세요.
- quote에는 질문의 근거가 된 문장을 [논문]에서 한 글자도 바꾸지 말고 그대로 옮기세요.
- topic에는 무엇을 묻는지 한국어 2~5단어로 적으세요.
- 이 JSON만 출력하세요: {{"topic": "주제", "question": "질문", "source": 글 번호, "quote": "원문 문장"}}"""),
    ("human", "[논문]\n{context}"),
])


class Draft(BaseModel):
    topic: str = ""
    question: str
    source: int
    quote: str


def make_question(kind: str, query: str, instruction: str, fallback: str) -> dict:
    """근거 문장이 논문에 없는 질문은 버리고 최대 2회 다시 만듭니다. 그래도 안 되면 예비 질문을 씁니다."""
    topic = COMMON_TOPICS.get(kind)
    docs = [doc for doc, _ in search(query, k=5, roles=("main",))]
    for attempt in range(1 + MAX_REGENERATIONS):
        # temperature가 0이라 같은 입력에는 같은 답이 나오므로, 다시 만들 때는 근거 후보의 순서를 바꿉니다
        candidates = docs[attempt:] + docs[:attempt]
        try:
            draft = call_json("질문 만들기", settings.llm_model, prompt, Draft,
                              instruction=instruction, context=format_docs(candidates))
        except LLMFormatError:
            continue
        if draft.question.strip() and 1 <= draft.source <= len(candidates):
            doc = candidates[draft.source - 1]
            # 방법 선택은 저자의 방법만 묻습니다. 다른 연구를 근거로 만든 질문은 버리고 다시 만듭니다
            if quote_exists(draft.quote, doc) and not (kind == "방법 선택" and _cites_others(draft.quote)):
                return {"kind": kind, "topic": topic or draft.topic.strip() or kind, "question": draft.question.strip(), "basis": to_evidence(doc, draft.quote)}
    return {"kind": kind, "topic": topic or kind, "question": fallback, "basis": None}


def make_questions() -> list[dict]:
    return [make_question(*question_type) for question_type in QUESTION_TYPES]
