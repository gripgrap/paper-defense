# 서비스 코드

논문을 검색 가능한 단위로 나누고, 답변의 주장을 원문과 대조해 판정과 복습 자료를 만든다. [웹 요청](api.py) → [심문 흐름](graph.py) → [검색](retrieval.py) → [판정](judge.py) 순서로 읽으면 답변 한 건을 추적할 수 있다.

오답을 조사할 때는 먼저 검색 결과에 정답 근거가 있었는지 확인한다.

| 작업 | 파일과 역할 |
|---|---|
| 논문 준비 | `papers.py` 기본 논문과 쪽수 설정 · `download.py` 원문 다운로드 · `library.py` 업로드 문서 관리 |
| 검색 | `ingest.py` 문단·표와 쪽수 추출 · `build_index.py` 색인 생성 · `retrieval.py` 검색 결과 결합과 재정렬 |
| 심문 | `questions.py` 질문 생성 · `graph.py` 재검색과 재질문 흐름 · `judge.py` 주장 추출과 판정 · `evidence.py` 인용문 검증 |
| 사용자 접점 | `api.py` 웹 API · `interview.py` 터미널 연습 · `report.py` 진단 보고서 |
| 근거와 복습 | [page_image.py](page_image.py) PDF 쪽 이미지와 근거 강조 · [guide.py](guide.py) 원문 기반 답변 틀과 사전 준비 · [report_pdf.py](report_pdf.py) 진단 보고서 PDF 출력 |
| 모델 호출 | `config.py` 환경 설정 · `models.py` 모델과 벡터 저장소 연결 · `llm.py` 응답 파싱과 호출 기록 |
| 검증 | `check_api.py` 모델 연결 · `check_flow.py` 심문 흐름 · `check_recheck.py` 모순 재확인 · `check_steps.py` 틀린 단계 찾기 · `eval_search.py` 검색 평가 · `eval_answers.py` 답변 평가 |

## 화면 수정

[static](static/)은 브라우저에 직접 제공된다. 내부 문서와 인증정보를 두지 않는다.

- 준비 화면은 `index.html`과 `prepare.js`, 심문은 `interview.html`과 `interview.js`, 보고서는 `report.html`과 `report.js`를 함께 확인한다.
- `common.js`와 `style.css`를 변경하면 세 화면을 모두 확인한다. API 응답 필드가 바뀌면 [관련 테스트](../tests/README.md)도 갱신한다.

[`__init__.py`](__init__.py)는 defense를 Python 패키지로 정의한다.
