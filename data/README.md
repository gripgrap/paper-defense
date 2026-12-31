# 평가 데이터

| 파일 | 용도 | 검토 기준 |
|---|---|---|
| [eval_answers.json](eval_answers.json) | 시험 답변과 기대 판정 | 문항 ID는 중복 없이 유지한다. 근거 없음은 빈 pages 배열을 사용한다. |
| [search_questions.json](search_questions.json) | 검색 질문과 정답 근거 | paper_id, 허용 쪽수, 인용문이 같은 문서를 가리키는지 확인한다. |

기본 주 논문은 인쇄 쪽수, 참고문헌은 PDF 순번을 쓴다. Chen(2018) 인쇄 46쪽은 PDF 62쪽이다. 정답 수정 시 원문 근거와 변경 사유를 PR에 적고 비교 실험은 같은 정답 버전으로 채점한다.

로컬에서 생성되는 `papers/`는 원문, `parsed/`는 파싱 결과, `library.json`은 화면에서 교체한 문서 목록이다. 세 항목은 Git에서 제외한다. [기본 문서 준비 및 평가](../README.md#성능-평가)
