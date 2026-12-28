"""Docling으로 PDF를 읽고, 쪽 번호를 붙인 청크로 나눕니다."""
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import pymupdf
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from .config import settings
from .evidence import is_table_caption, section_number
from .papers import Paper, current_papers

_REFERENCES = re.compile(r"^(?:\d+\.?\s+)?(?:references|bibliography)$", re.IGNORECASE)


@lru_cache
def _converter():
    # 불러오는 데 시간이 걸려서, 논문을 새로 읽을 때만 가져옵니다
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    # 논문 PDF에는 글자 정보가 들어 있어서 OCR은 끄고 표 구조만 읽습니다
    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def _compact_table(markdown: str) -> str:
    """칸을 맞추려고 넣은 빈칸과 줄표를 줄입니다."""
    return re.sub(r"-{3,}", "---", re.sub(r" {2,}", " ", markdown))


def extract_blocks(document) -> list[dict]:
    """Docling 문서를 (PDF 쪽수, 종류, 글) 목록으로 바꿉니다. 두 쪽에 걸친 문단은 쪽마다 나눕니다."""
    from docling_core.types.doc import DocItemLabel, SectionHeaderItem, TableItem, TextItem

    blocks = []
    # 표 제목은 표와 함께 나오므로 따로 한 번 더 넣지 않습니다
    table_captions = {ref.cref for table in document.tables for ref in table.captions}
    for item, _ in document.iterate_items():
        if not item.prov or item.self_ref in table_captions:
            continue
        if isinstance(item, TableItem):
            blocks.append({"pdf_page": item.prov[0].page_no, "kind": "table",
                           "text": _compact_table(item.export_to_markdown(document))})
        elif isinstance(item, TextItem):
            is_heading = isinstance(item, SectionHeaderItem) or item.label == DocItemLabel.TITLE
            pages = [p.page_no for p in item.prov]
            if len(set(pages)) == 1:
                blocks.append({"pdf_page": pages[0], "kind": "heading" if is_heading else "text", "text": item.text})
            else:
                for prov in item.prov:
                    start, end = prov.charspan
                    blocks.append({"pdf_page": prov.page_no, "kind": "text", "text": item.text[start:end]})
    return [b for b in blocks if b["text"].strip()]


def read_blocks(paper: Paper, path: Path) -> list[dict]:
    """처음 한 번만 Docling으로 읽고, 다음부터는 저장해 둔 결과를 씁니다."""
    cache = settings.parsed_dir / f"{paper.id}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    print(f"Docling으로 읽는 중: {paper.filename}", flush=True)
    page_range = (paper.first_pdf_page, paper.last_pdf_page or 10_000)
    blocks = extract_blocks(_converter().convert(path, page_range=page_range).document)
    settings.parsed_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(blocks, ensure_ascii=False, indent=1), encoding="utf-8")
    return blocks


def to_pages(paper: Paper, blocks: list[dict]) -> list[Document]:
    """쪽마다 Document 하나를 만듭니다. page는 논문에 인쇄된 쪽수, pdf_page는 파일에서의 쪽수입니다."""
    texts: dict[int, list[str]] = {}
    sections: dict[int, str] = {}       # 그 쪽이 시작될 때의 절 번호
    section = ""
    for block in blocks:
        # 끝 쪽을 정하지 않은 논문은 참고문헌 목록이 나오면 거기서 멈춥니다
        if not paper.last_pdf_page and block["kind"] == "heading" and _REFERENCES.match(block["text"].strip()):
            break
        if block["pdf_page"] <= paper.page_offset:      # 인쇄 쪽수가 시작되기 전의 표지와 차례
            continue
        sections.setdefault(block["pdf_page"], section)
        texts.setdefault(block["pdf_page"], []).append(block["text"].strip())
        section = section_number(block["text"]) or section
    return [Document(page_content="\n\n".join(texts[pdf_page]), metadata={
                "paper_id": paper.id,
                "title": paper.cite,
                "role": paper.role,
                "page": pdf_page - paper.page_offset,
                "pdf_page": pdf_page,
                "section": sections[pdf_page],
            }) for pdf_page in sorted(texts)]


def split_pages(pages: list[Document]) -> list[Document]:
    """문단 단위로 나누되 앞뒤를 조금 겹칩니다. 청크가 쪽을 넘지 않아서 쪽수가 하나로 정해집니다."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""], keep_separator="end",
    )
    chunks = splitter.split_documents(pages)
    counts: dict[tuple[str, int], int] = {}
    last_section: dict[tuple[str, int], str] = {}
    last_caption: dict[tuple[str, int], str] = {}
    for chunk in chunks:
        key = (chunk.metadata["paper_id"], chunk.metadata["pdf_page"])
        counts[key] = counts.get(key, 0) + 1
        # 다음 청크가 어느 절에서 시작하는지 알 수 있게 이 청크의 마지막 절 번호를 넘깁니다
        # 표가 제목과 떨어져 나뉘면 제목을 다시 붙입니다. 그래야 몇 번 표인지 알 수 있습니다
        if chunk.page_content.startswith("|") and key in last_caption:
            chunk.page_content = f"{last_caption[key]}\n\n{chunk.page_content}"
        captions = [p for p in chunk.page_content.split("\n\n") if is_table_caption(p)]
        last_caption.update({key: captions[-1]} if captions else {})
        section = last_section.get(key, chunk.metadata["section"])
        numbers = [n for n in map(section_number, chunk.page_content.split("\n\n")) if n]
        last_section[key] = numbers[-1] if numbers else section
        chunk.metadata["section"] = section
        chunk.metadata["chunk_id"] = f"{key[0]}-p{chunk.metadata['page']}-{counts[key]}"
    return chunks


def find_page_offset(path: Path) -> int:
    """쪽 맨 위나 맨 아래에 인쇄된 숫자를 보고, PDF 쪽수에서 뺄 값을 찾습니다. 못 찾으면 0입니다."""
    votes: Counter[int] = Counter()
    with pymupdf.open(path) as pdf:
        for number, page in enumerate(pdf, start=1):
            lines = [line.strip() for line in page.get_text().splitlines() if line.strip()]
            printed = {int(line) for line in lines[:2] + lines[-2:] if line.isdecimal() and len(line) <= 4}
            votes.update({number - n for n in printed if number - n >= 0})
        if votes:
            offset, count = votes.most_common(1)[0]
            if count >= 3 and count >= 0.5 * (len(pdf) - offset):
                return offset
    return 0


def load_all() -> tuple[list[Document], list[Document]]:
    papers = current_papers()
    missing = [p.filename for p in papers if not (settings.papers_dir / p.filename).exists()]
    if missing:
        raise SystemExit(f"PDF가 없습니다: {', '.join(missing)}\n먼저 uv run python -m defense.download 를 실행하세요.")
    pages = [page for p in papers for page in to_pages(p, read_blocks(p, settings.papers_dir / p.filename))]
    return pages, split_pages(pages)
