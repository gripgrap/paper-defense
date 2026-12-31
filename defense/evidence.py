"""근거 문장이 정말 검색한 글에 있는지 확인합니다. 위치는 모델이 아니라 저장된 값에서 가져옵니다."""
import re

from langchain_core.documents import Document

MIN_QUOTE_LENGTH = 12
_SECTION = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+[A-Z][^\n]{0,90}$")
_CHAPTER = re.compile(r"^Chapter (\d+)$")     # 장 제목 문단. 그 장의 첫 절이 나오기 전까지 위치를 정합니다
_TABLE = re.compile(r"^Table (\d+(?:\.\d+)?)\s*[:.](?!\d)")   # "Table 6.1 shows …" 같은 본문은 표 제목이 아닙니다


def section_number(paragraph: str) -> str:
    """절 제목이면 번호를 돌려줍니다. 예: '3.3.3.3 Ablation studies' -> '3.3.3.3', 'Chapter 5' -> '5장'"""
    chapter = _CHAPTER.match(paragraph.strip())
    if chapter:
        return f"{chapter.group(1)}장"
    match = _SECTION.match(paragraph.strip())
    return match.group(1) if match and not paragraph.strip().endswith(".") else ""


def is_table_caption(paragraph: str) -> bool:
    return bool(_TABLE.match(paragraph))


def _normalize(text: str) -> str:
    text = text.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}))
    return re.sub(r"\s+", " ", text).strip().lower()


def find_quote(quote: str, text: str) -> str:
    """원문에서 같은 부분을 찾아 원문 그대로 돌려줍니다. 대소문자, 빈칸, 따옴표와 줄표 모양의 차이는 넘어갑니다."""
    words = _normalize(quote).split(" ")
    if len(" ".join(words)) < MIN_QUOTE_LENGTH:
        return ""
    alike = {'"': "[\"“”]", "'": "['‘’]", "-": "[-–—]"}
    pattern = r"\s+".join("".join(alike.get(c, re.escape(c)) for c in word) for word in words)
    match = re.search(pattern, text, re.IGNORECASE)
    return match.group(0) if match else ""


def quote_exists(quote: str, doc: Document) -> bool:
    return bool(find_quote(quote, doc.page_content))


def _place(quote: str, doc: Document) -> str:
    """인용문이 들어 있는 표나 절. 예: '표 3.5', '3.3.3.3절', '5장'"""
    section, table = doc.metadata.get("section", ""), ""
    for paragraph in doc.page_content.split("\n\n"):
        caption = _TABLE.match(paragraph)
        if caption:
            table = caption.group(1)
        elif not paragraph.startswith("|"):
            table = ""
        section = section_number(paragraph) or section
        if _normalize(quote) in _normalize(paragraph):
            break
    if table:
        return f"표 {table}"
    return section if section.endswith("장") else f"{section}절" if section else ""


def to_evidence(doc: Document, quote: str) -> dict:
    quote = find_quote(quote, doc.page_content) or quote       # 모델이 쓴 글이 아니라 논문의 글을 보여 줍니다
    shown = re.sub(r"\s*\|\s*", " / ", " ".join(quote.split())).strip(" /")     # 표의 칸 구분을 읽기 쉽게 바꿉니다
    return {"text": doc.page_content, "quote": shown, "role": doc.metadata["role"],
            "title": doc.metadata["title"], "page": doc.metadata.get("page"),
            "paper_id": doc.metadata.get("paper_id", ""),
            "place": _place(quote, doc) if doc.metadata["role"] != "history" else "",
            "chunk_id": doc.metadata["chunk_id"]}


_NUMBERED = re.compile(r"근거\s*\[\d+\](?:\s*(?:와|과|,|및)\s*\[\d+\])*(으로|은|는|이|가|을|를|과|와)?")
_AFTER_VOWEL = {"으로": "로", "은": "는", "이": "가", "을": "를", "과": "와"}     # "[1]"을 지우면 받침 없는 "근거" 뒤에 붙습니다


def plain_reason(reason: str) -> str:
    """판정 이유의 "근거 [1]"은 화면에 글 번호가 없어 뜻이 없으므로 "근거"로 보여 줍니다."""
    return _NUMBERED.sub(lambda m: "근거" + _AFTER_VOWEL.get(m.group(1) or "", m.group(1) or ""), reason)


_UNITS = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9,
          "천": 1e3, "만": 1e4, "백만": 1e6, "천만": 1e7, "억": 1e8}
_VALUE = re.compile(r"(\d+(?:,\d{3})+|\d+(?:\.\d+)?)\s*(천만|백만|천|만|억|(?:k|thousand|m|million|b|billion)(?![A-Za-z]))?",
                    re.IGNORECASE)


def number_values(text: str) -> set[float]:
    """글에 나온 수를 값으로 바꿉니다. 127k, 127,000, 12만 7천, 127천은 모두 127000입니다.
    단위 없는 한 자리 수(1장, #6)는 셀 때 흔히 써서 보지 않습니다."""
    values, last, last_end = [], None, -1
    for m in _VALUE.finditer(text):
        digits, unit = m.group(1), (m.group(2) or "").lower()
        # "1점"이나 "5%"는 문서 번호와 달리 한 자리여도 판정의 핵심 수치다.
        measured = re.match(r"(?:점|%|퍼센트|초|배|토큰)", text[m.end():])
        value = float(digits.replace(",", "")) * _UNITS.get(unit, 1)
        korean = unit in ("천만", "백만", "천", "만", "억")
        # "12만 7천"처럼 큰 단위 뒤에 작은 단위가 바로 이어지면 한 수입니다
        if korean and last is not None and not text[last_end:m.start()].strip() and value < last[1]:
            values[-1] += value
            last = (values[-1], _UNITS[unit])
        else:
            if not unit and not measured and "." not in digits and len(digits) < 2:
                last = None
                continue
            values.append(value)
            last = (value, _UNITS[unit]) if korean else None
        last_end = m.end()
    return {round(v, 6) for v in values}


def shown_reason(finding: dict) -> str:
    """화면, 재질문, 보고서에 보여 줄 판정 이유. 근거 문장과 주장에 없는 값이 하나라도 있으면 보여 주지 않습니다.
    모델이 127k를 "127만"으로 옮기는 일이 있어, 이유보다 원문을 믿게 합니다. 판정은 바꾸지 않습니다."""
    reason = plain_reason(finding.get("reason") or "").strip()
    quote = finding["evidence"]["quote"] if finding.get("evidence") else ""
    if number_values(reason) - number_values(quote) - number_values(finding.get("claim", "")):
        return ""
    return reason


def location(evidence: dict) -> str:
    if evidence["role"] == "history":
        return evidence["title"]
    name = "내 논문" if evidence["role"] == "main" else f"참고문헌 {evidence['title']}"
    return f"{name} {evidence['page']}쪽 {evidence['place']}".strip()


def format_docs(docs: list[Document]) -> str:
    kinds = {"main": "내 논문", "core": "참고문헌", "extra": "참고문헌", "history": "앞선 답변"}
    return "\n\n".join(f"[{i}] ({kinds[d.metadata['role']]})\n{d.page_content}" for i, d in enumerate(docs, 1))
