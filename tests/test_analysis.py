import csv
from dataclasses import replace

import pytest

from analysis.report import render
from analysis.results import read_run, summarize
from defense.eval_answers import DETAIL_FIELDS


@pytest.fixture
def run(tmp_path):
    path = tmp_path / "detail.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, DETAIL_FIELDS)
        writer.writeheader()
        for i, (expected, verdict, passed, seconds) in enumerate([
            ("모순", "모순", False, 10), ("일치", "모순", False, 12),
            ("근거 없음", "근거 없음", True, 2), ("일치", "오류", False, 100),
        ], 1):
            writer.writerow(dict(id=i, expected=expected, verdict=verdict, correct=expected == verdict,
                                 correct_with_page=passed,
                                 seconds=seconds, calls=2, quotes=0, quotes_on_page=0, page_matches=False,
                                 answer_pages=[] if i == 3 else [8], error="private" if i == 4 else ""))
    return read_run(path)


def test_quality_and_latency_have_different_denominators(run):
    result = summarize(run)
    assert result["판정과 근거 정답"] == "1/4"
    assert result["판정 정답"] == "2/4"
    assert result["잘못된 추궁"] == "1/2"
    assert result["10초 내 정상 완료"] == "2/4"
    assert result["평균 시간"] == "8.00초"
    assert result["중앙 시간"] == "10.00초"
    assert summarize({4: run[4]})["평균 시간"] == "—"


def test_report_matches_by_id_and_escapes_labels(run):
    page = render({"<A>": run, "B": dict(reversed(run.items()))}, "테스트")
    assert "&lt;A&gt;" in page and "private" not in page
    assert page.count("근거 미달 · 모순") == 2


def test_different_gold_pages_or_items_block_comparison(run):
    with pytest.raises(ValueError, match="정답 기준"):
        render({"A": run, "B": {**run, 1: replace(run[1], pages=(100,))}}, "")
    with pytest.raises(ValueError, match="문항 번호"):
        render({"A": run, "B": {1: run[1]}}, "")


def test_summary_is_not_detail_csv(tmp_path):
    path = tmp_path / "summary.csv"
    path.write_text("시각,방식\n12:00,ours\n", encoding="utf-8")
    with pytest.raises(ValueError, match="2행"):
        read_run(path)


def test_verified_page_and_duplicate_id(tmp_path, run):
    path = tmp_path / "detail.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    row.update(quotes=2, quotes_on_page=1, page_matches=True, correct_with_page=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, DETAIL_FIELDS)
        writer.writeheader()
        writer.writerow(row)
    assert summarize(read_run(path))["인용문 존재"] == "1/2"
    with path.open("a", encoding="utf-8", newline="") as stream:
        csv.DictWriter(stream, DETAIL_FIELDS).writerow(row)
    with pytest.raises(ValueError, match="중복"):
        read_run(path)


@pytest.mark.parametrize("field,value", [("correct", "False"), ("answer_pages", "[]")])
def test_invalid_gold_or_verdict_flags_are_rejected(tmp_path, run, field, value):
    path = tmp_path / "detail.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    row[field] = value
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, DETAIL_FIELDS)
        writer.writeheader()
        writer.writerow(row)
    with pytest.raises(ValueError, match="불일치"):
        read_run(path)
