from datetime import datetime

import pytest

from analysis.archive import classify, link_calls
from analysis.results import Item


def calls():
    return [{"time": f"2026-12-29T10:38:0{i}", "step": step,
             "model": "furiosa-ai/gpt-oss-120b" + (" (low)" if i < 3 else "")}
            for i, step in enumerate(["주장 추출", "검색어 바꾸기", "근거 확인", "판정"])]


def test_identify_actual_grade_effort():
    batch = calls()
    assert classify({1: batch}) == ("120B", "Low")
    batch[2]["model"] = batch[3]["model"]
    assert classify({1: batch}) == ("120B", "기본")
    batch[0]["model"] = "gpt-oss-20b"
    with pytest.raises(ValueError, match="주 모델"):
        classify({1: batch})


def test_missing_and_delayed_calls_are_not_silently_matched():
    start = datetime(2026, 12, 29, 10, 38)
    items = {1: Item("일치", (1,), "일치", True, 3, 4, 1, 1)}
    batch = calls()
    assert link_calls(start, items, batch) == {1: batch}
    with pytest.raises(ValueError, match="경계"):
        link_calls(start, items, batch[:-1])
    batch[-1]["time"] = "2026-12-29T10:39:03"
    with pytest.raises(ValueError, match="시각"):
        link_calls(start, items, batch)
