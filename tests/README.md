# 기능별 테스트

검색, 판정, 화면, 분석 중 변경한 영역에 맞는 검사를 고른다. 기본 검사는 모델 응답을 대체해 실행하며 실제 논문 파싱 결과가 필요한 검사는 integration으로 분리한다.

| 파일 | 확인하는 동작 |
|---|---|
| [test_analysis.py](test_analysis.py) | 평가 CSV 집계와 비교 보고서 |
| [test_api.py](test_api.py) | 웹 요청과 심문 세션 전환 |
| [test_archive.py](test_archive.py) | 공유 ZIP 분석과 호출 기록 연결 |
| [test_check_flow.py](test_check_flow.py) | 시나리오별 심문 흐름 검사 |
| [test_eval_answers.py](test_eval_answers.py) | 답변 평가와 정답 기준 |
| [test_eval_data.py](test_eval_data.py) | 평가 입력의 필수 항목과 정합성 |
| [test_evidence_reason.py](test_evidence_reason.py) | 근거와 판정 이유의 숫자 검증 |
| [test_graph.py](test_graph.py) | 판정 분기와 재질문 처리 |
| [test_guide.py](test_guide.py) | 원문 인용과 답변 틀 |
| [test_ingest.py](test_ingest.py) | 페이지 번호, 표와 문단 분할 |
| [test_llm.py](test_llm.py) | 빠른 모드에서 단계별 추론 설정과 호출 기록 |
| [test_model_comparison.py](test_model_comparison.py) | 20B와 120B의 평가 결과 비교 |
| [test_models.py](test_models.py) | 모델별 추론 설정과 실제 응답 모델 확인 |
| [test_page_image.py](test_page_image.py) | PDF 근거 영역과 강조 표시 |
| [test_questions.py](test_questions.py) | 질문 생성과 시연 질문 선택 |
| [test_report_pdf.py](test_report_pdf.py) | 진단 보고서 PDF 생성 |
| [test_reread.py](test_reread.py) | 보고서에서 다시 읽을 쪽 표시 |
| [test_retrieval.py](test_retrieval.py) | 검색 후보 병합과 순위 |
| [test_source_search.py](test_source_search.py) | 지정 문헌의 검색 범위와 출처 유지 |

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
