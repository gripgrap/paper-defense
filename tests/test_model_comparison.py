from analysis.archive import Trial, diagnose, model_metrics
from analysis.results import Item


def test_model_metrics_separates_errors_and_page_misses():
    items = {
        1: Item("모순", (46,), "근거 없음", False, 5, 1, 0, 0),
        6: Item("일치", (80,), "오류", False, 8, 1, 0, 0),
        8: Item("일치", (83,), "일치", False, 7, 1, 1, 1),
    }
    trial = Trial("12/29 14:26", "20B", "미확인", items,
                  {1: [{"step": "근거 확인"}], 6: [{"step": "판정"}], 8: [{"step": "판정"}]}, {})
    stats = model_metrics([trial])
    assert stats["정상 평균 초"] == 6
    assert stats["전체 평균 초"] == 6.67
    assert stats["10초 내 정상"] == 2
    assert stats["종합 정답"] == 0 and stats["판정 정답"] == 1
    assert "판정 미진입" in diagnose(trial, 1)
    assert "형식 오류" in diagnose(trial, 6)
    assert "83쪽" in diagnose(trial, 8)
