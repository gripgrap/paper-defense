"""실제 모델 없이 평가 입력의 구조와 문항 식별자를 검증한다."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"


def test_answer_items():
    items = json.loads((DATA / "eval_answers.json").read_text(encoding="utf-8"))
    assert items and len({item["id"] for item in items}) == len(items)
    for item in items:
        assert item["question"].strip() and item["answer"].strip()
        assert item["expected"] in {"일치", "모순", "근거 없음", "참고문헌과 다름"}
        pages = item["pages"]
        assert isinstance(pages, list)
        assert all(type(page) is int and page > 0 for page in pages)
        assert bool(pages) == (item["expected"] != "근거 없음"), item["id"]


def test_search_items():
    items = json.loads((DATA / "search_questions.json").read_text(encoding="utf-8"))
    assert items
    for item in items:
        for field in ("question", "query", "paper_id", "evidence"):
            assert item[field].strip()
        assert item["pages"] and all(type(p) is int and p > 0 for p in item["pages"])
