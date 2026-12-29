import json

import pytest
from langchain_core.documents import Document

from defense.config import PROJECT_DIR, settings
from defense.ingest import load_all, to_pages
from defense.papers import DEFAULT_PAPERS as PAPERS, Paper

needs_parsed = pytest.mark.skipif(
    not all((settings.parsed_dir / f"{p.id}.json").exists() for p in PAPERS),
    reason="먼저 defense.download 와 defense.build_index --dry-run 실행")


@pytest.fixture(scope="module")
def loaded():
    return load_all()


def test_paragraph_across_two_pages_keeps_both_page_numbers():
    from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ProvenanceItem

    from defense.ingest import extract_blocks

    box = BoundingBox(l=0, t=0, r=1, b=1)
    document = DoclingDocument(name="x")
    item = document.add_text(label=DocItemLabel.TEXT, text="first part second part",
                             prov=ProvenanceItem(page_no=1, bbox=box, charspan=(0, 10)))
    item.prov.append(ProvenanceItem(page_no=2, bbox=box, charspan=(11, 22)))
    assert [(b["pdf_page"], b["text"]) for b in extract_blocks(document)] == [(1, "first part"), (2, "second part")]


def test_printed_page_and_stop_at_references():
    blocks = [{"pdf_page": 17, "kind": "text", "text": "body"}, {"pdf_page": 18, "kind": "heading", "text": "References"},
              {"pdf_page": 18, "kind": "text", "text": "[1] someone"}]
    pages = to_pages(Paper("x", "x", "x", "main", page_offset=16), blocks)
    assert [(p.metadata["page"], p.page_content) for p in pages] == [(1, "body")]


@pytest.mark.integration
@needs_parsed
def test_evidence_is_on_the_expected_printed_page(loaded):
    _, chunks = loaded
    for item in json.loads((PROJECT_DIR / "data" / "search_questions.json").read_text(encoding="utf-8")):
        pages = {c.metadata["page"] for c in chunks
                 if c.metadata["paper_id"] == item["paper_id"] and item["evidence"] in " ".join(c.page_content.split())}
        assert pages & set(item["pages"]), item["question"]


@pytest.mark.integration
@needs_parsed
def test_table_rows_stay_together(loaded):
    _, chunks = loaded
    assert any(c.metadata["page"] == 46 and "| Full | 78.8 |" in c.page_content for c in chunks)


@pytest.mark.integration
@needs_parsed
def test_chunk_ids_are_unique_and_every_paper_is_indexed(loaded):
    _, chunks = loaded
    ids = [c.metadata["chunk_id"] for c in chunks]
    assert len(ids) == len(set(ids))
    assert {c.metadata["paper_id"] for c in chunks} == {p.id for p in PAPERS}


@pytest.mark.integration
@needs_parsed
def test_last_page_is_before_the_bibliography(loaded):
    pages, _ = loaded
    assert max(p.metadata["page"] for p in pages if p.metadata["paper_id"] == "chen2018") == 125


def test_quote_is_shown_as_written_in_the_paper():
    from defense.evidence import find_quote
    text = "Before. The Result–is “79.0” on\nthe test set."
    assert find_quote("THE RESULT-IS \"79.0\" on the test", text) == "The Result–is “79.0” on\nthe test"
    assert find_quote("the result-is 80.0 on the test", text) == ""


@pytest.mark.integration
@needs_parsed
def test_table_split_from_its_caption_keeps_the_table_number(loaded):
    from defense.evidence import to_evidence
    chunk = next(c for c in loaded[1] if c.metadata["paper_id"] == "chen2018" and c.metadata["page"] == 45
                 and "79.0" in c.page_content and "|---" in c.page_content)
    row = next(line for line in chunk.page_content.splitlines() if "79.0" in line)
    assert to_evidence(chunk, row)["place"] == "표 3.4"


def test_sentence_starting_with_a_table_number_is_not_a_caption():
    from defense.evidence import to_evidence
    text = "Table 6.1 shows the distribution of domains.\n\nTable 6.2: Statistics of the dataset."
    doc = Document(text, metadata={"role": "main", "title": "T", "page": 107, "section": "6.2.2", "chunk_id": "x"})
    assert to_evidence(doc, "shows the distribution")["place"] == "6.2.2절"
    assert to_evidence(doc, "Statistics of the dataset")["place"] == "표 6.2"


def test_chapter_title_gives_chapter_not_section():
    from defense.evidence import section_number, to_evidence
    assert section_number("Chapter 5") == "5장"
    assert section_number("Chapter 5 shows the results.") == ""
    text = "Chapter 3\n\nNeural Reading Comprehension Models\n\nIn this chapter, we will cover the models."
    doc = Document(text, metadata={"role": "main", "title": "T", "page": 26, "section": "2.4", "chunk_id": "x"})
    assert to_evidence(doc, "we will cover the models")["place"] == "3장"
    doc = Document("introduce an open-domain system.", metadata={"role": "main", "title": "T", "page": 79,
                                                                  "section": "5장", "chunk_id": "y"})
    assert to_evidence(doc, "introduce an open-domain system")["place"] == "5장"


@pytest.mark.integration
@needs_parsed
def test_places_on_chapter_starts_and_tables(loaded):
    from defense.evidence import to_evidence
    _, chunks = loaded
    main = [c for c in chunks if c.metadata["role"] == "main"]

    def place(page: int, text: str) -> str:
        chunk = next(c for c in main if c.metadata["page"] == page and text in c.page_content)
        return to_evidence(chunk, text)["place"]

    assert place(26, "In this chapter, we will cover the essence") == "3장"
    first = next(c for c in main if c.metadata["page"] == 79)
    assert to_evidence(first, first.page_content.split("\n\n")[0][:60])["place"] == "5장"
    assert place(46, "| Full | 78.8 |") == "표 3.5"
