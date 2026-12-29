# 변경에 맞는 테스트 찾기

| 변경 영역 | 확인할 파일 |
|---|---|
| API와 심문 흐름 | `test_api.py`, `test_graph.py`, `test_check_flow.py` |
| PDF 쪽수, 표, 청크, 검색 | `test_ingest.py`, `test_retrieval.py` |
| 모델별 생각 길이 설정 | `test_models.py` |
| 평가 입력과 채점 | `test_eval_data.py`, `test_eval_answers.py` |

프로젝트 루트에서 실행한다. 한 파일만 확인하려면 예를 들어 `uv run pytest -q tests/test_eval_data.py`를 사용한다.

```powershell
# CI와 같은 단위 테스트
uv run --locked pytest -q -m "not integration" --strict-markers

# 실제 PDF가 필요한 통합 테스트
uv run python -m defense.download
uv run python -m defense.build_index --dry-run
uv run pytest -q -m integration -rs
```

파싱 결과가 없으면 통합 테스트가 건너뛰어질 수 있다. 실행 결과에서 skipped 사유를 확인한다. 이 검사는 실제 NPU 판정 성능을 측정하지 않는다.
