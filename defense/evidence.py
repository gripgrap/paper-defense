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


def location(evidence: dict) -> str:
    if evidence["role"] == "history":
        return evidence["title"]
    name = "내 논문" if evidence["role"] == "main" else f"참고문헌 {evidence['title']}"
    return f"{name} {evidence['page']}쪽 {evidence['place']}".strip()


def format_docs(docs: list[Document]) -> str:
    kinds = {"main": "내 논문", "core": "참고문헌", "extra": "참고문헌", "history": "앞선 답변"}
    return "\n\n".join(f"[{i}] ({kinds[d.metadata['role']]})\n{d.page_content}" for i, d in enumerate(docs, 1))
