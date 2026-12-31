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
     "저자가 자기 시스템에 쓴 방법 중, 논문에 이유가 적혀 있는 것을 골라 왜 그렇게 했는지 물으세요.",
     "이 방법을 고른 이유는 무엇입니까?"),
    ("한계", "limitations, failure cases and future work",
     "저자의 방법이나 이 연구에서 저자가 인정한 한계, 실패한 사례만 묻습니다. 기존 방식이나 다른 연구의 단점은 묻지 않습니다.",
     "이 연구의 가장 큰 한계는 무엇입니까?"),
    ("맞춤 1", "ablation study performance drops when features are removed",
     "실험 결과에서 설명이 더 필요한 약점을 찾아 구체적으로 묻습니다.",
     "실험에서 성능에 가장 큰 영향을 준 요소는 무엇이고, 어떻게 확인했습니까?"),
    ("맞춤 2", "our system performs worse than another system, comparison results",
     "다른 시스템보다 결과가 낮거나 비교 조건이 다른 곳을 찾아 구체적으로 묻습니다.",
     "다른 시스템과의 비교가 공정하다고 볼 수 있는 이유는 무엇입니까?"),
]

_CITATION = re.compile(r"et al\.|\([A-Z][^()]*\d{4}[a-z]?\)")     # "Huang et al.", "(Gormley and Tong, 2015)"
_AUTHOR = re.compile(r"\b(we|our|us)\b", re.IGNORECASE)


_ASKS = re.compile(r"무엇|무슨|왜|어떻게|어떤|어느|얼마|언제|어디|누가")     # 예/아니오가 아니라 내용을 묻는 말
_REQUEST = re.compile(r"(주실 수 있|주시겠)습니까\?$")       # "설명해 주실 수 있습니까?"는 예/아니오로 답할 수 있습니다
_PERCENT = re.compile(r"\d\s*%")
_TABLE = re.compile(r"\|.*\|")       # 표의 행(칸을 |로 나눈 글). 숫자만 늘어서 있어 질문의 근거 문장이 되지 못합니다


def _breaks_rules(question: str, quote: str) -> bool:
    """지시문에 적은 형식을 모델이 어긴 질문. 다시 만듭니다."""
    return (not question.endswith("니까?") or not _ASKS.search(question) or bool(_REQUEST.search(question))
            or bool(_PERCENT.search(question)) or bool(_TABLE.search(quote)))


# 이유나 목적을 말하는 영어 표현. 방법 선택 질문의 근거 문장에 이유가 적혀 있는지 봅니다
_GIVES_REASON = re.compile(
    r"\b(because|since|therefore|thus|hence|due to|in order to|so that|so as to|to address|to handle|to deal with|"
    r"to tackle|to overcome|motivated by|the reason|this is why|which is why|"
    r"alleviat(?:e|es|ed|ing)|avoid(?:s|ed|ing)?|enabl(?:e|es|ed|ing)|allow(?:s|ed|ing)?)\b", re.IGNORECASE)
NO_REASON_RETRY = '방금 쓴 근거 문장 말고, 이유가 적힌 다른 문장을 고르세요: "{quote}"'


def _asks_why(question: str) -> bool:
    """방법 선택 질문은 고른 이유를 물어야 합니다."""
    return "왜" in question or "이유" in question


def _method_without_reason(question: str, quote: str) -> bool:
    """방법 선택 질문인데 이유를 묻지 않거나, 근거 문장에 이유가 적혀 있지 않은 질문. 답할 근거가 없는 질문이 됩니다."""
    return not _asks_why(question) or not _GIVES_REASON.search(quote)


def _cites_others(quote: str) -> bool:
    """다른 연구를 인용만 하고 저자가 한 일(we, our)은 없는 문장."""
    return bool(_CITATION.search(quote)) and not _AUTHOR.search(quote)


COMMON_TOPICS = {"연구 기여": "연구 기여", "방법 선택": "방법을 고른 이유", "한계": "연구의 한계"}   # 보고서에 쓰는 이름

prompt = ChatPromptTemplate.from_messages([
    ("system", """당신은 졸업 논문 심사위원입니다. [논문]의 내용을 근거로 한국어 질문을 하나 만드세요.
- {instruction}
- 한 문장으로, 한 가지만 물으세요.
- "예/아니오"로 답할 수 있는 질문은 만들지 말고 무엇, 왜, 어떻게로 물으세요.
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


def _same_quote(quote: str) -> str:
    return " ".join(quote.split()).casefold()


def make_question(kind: str, query: str, instruction: str, fallback: str, used_quotes: set[str] | None = None) -> dict:
    """근거 문장이 논문에 없거나, 형식을 어겼거나, 앞 질문과 같은 근거 문장을 쓴 질문은 버리고 최대 2회 다시 만듭니다.
    그래도 안 되면 예비 질문을 씁니다."""
    used = used_quotes if used_quotes is not None else set()
    topic = COMMON_TOPICS.get(kind)
    docs = [doc for doc, _ in search(query, k=5, roles=("main",))]
    note = ""       # 근거 문장에 이유가 없어 버렸을 때, 다시 만들 때 그 문장을 피하라고 알립니다
    for attempt in range(1 + MAX_REGENERATIONS):
        # temperature가 0이라 같은 입력에는 같은 답이 나오므로, 다시 만들 때는 근거 후보의 순서를 바꿉니다
        candidates = docs[attempt:] + docs[:attempt]
        try:
            draft = call_json("질문 만들기", settings.llm_model, prompt, Draft,
                              instruction=f"{instruction}\n- {note}" if note else instruction, context=format_docs(candidates))
        except LLMFormatError:
            continue
        if draft.question.strip() and 1 <= draft.source <= len(candidates):
            doc = candidates[draft.source - 1]
            # 방법 선택은 저자의 방법을 고른 이유만 묻습니다. 다른 연구를 근거로 했거나 이유를 묻지 않으면 다시 만듭니다
            question = draft.question.strip()
            if kind == "방법 선택" and not _GIVES_REASON.search(draft.quote):
                note = NO_REASON_RETRY.format(quote=draft.quote.strip())
            if (quote_exists(draft.quote, doc)
                    and not (kind == "방법 선택" and (_cites_others(draft.quote) or _method_without_reason(question, draft.quote)))
                    and not _breaks_rules(question, draft.quote)
                    and _same_quote(draft.quote) not in used):      # 같은 문장으로 두 번 묻지 않습니다
                used.add(_same_quote(draft.quote))
                return {"kind": kind, "topic": topic or draft.topic.strip() or kind, "question": question, "basis": to_evidence(doc, draft.quote)}
    return {"kind": kind, "topic": topic or kind, "question": fallback, "basis": None}


def rehearsal_questions() -> list[dict]:
    """기본 논문 시연에서 질문만 고정합니다. 답과 근거는 매번 새로 검증합니다."""
    prompts = [
        ("한계", "방해 문장", "지문 끝에 방해 문장을 넣으면 독해 모델의 성능은 어떻게 됩니까?"),
        ("맞춤 1", "독해 성능", "SQuAD 시험 데이터에서 모델의 성능은 어땠습니까?"),
        ("방법 선택", "문서 검색", "Document Retriever는 질문마다 글을 몇 개 찾아서 넘깁니까?"),
        ("연구 기여", "대화형 독해", "CoQA 데이터의 규모는 어느 정도입니까?"),
        ("맞춤 2", "사용자 평가", "실제 사용자가 써 본 결과가 있습니까?"),
    ]
    return [dict(kind=k, topic=t, question=q, basis=None) for k, t, q in prompts]


def make_questions() -> list[dict]:
    if settings.rehearsal and not settings.library_path.exists():
        return rehearsal_questions()
    used_quotes: set[str] = set()
    return [make_question(*question_type, used_quotes=used_quotes) for question_type in QUESTION_TYPES]
