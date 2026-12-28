# 논문 디펜스 심문관

졸업 논문 답변을 논문과 대조해, 어긋나는 곳을 근거 문장과 쪽수로 알려 주는 서비스입니다.
준비, 심문, 진단 보고서 화면으로 사용합니다.

## 처음 실행하기 (Windows PowerShell)

수업에서 설치한 uv가 필요합니다. 이 폴더에서 차례로 실행하세요.

```powershell
uv sync
copy .env.example .env      # Mac은 cp .env.example .env
```

`.env`를 열어 `RNGD_API_KEY`에 수업에서 받은 키를 넣습니다. 키는 채팅이나 git에 올리지 마세요.

```powershell
uv run python -m defense.check_api      # 1. 모델 4개가 응답하는지 확인
uv run python -m defense.download       # 2. 논문 PDF 6개 내려받기
uv run python -m defense.build_index    # 3. Docling으로 읽고 임베딩해서 저장
uv run python -m defense.eval_search    # 4. 질문 5개로 검색 방식 3가지 비교
uv run python -m defense.interview      # 5. 터미널에서 심문해 보기 (선택)
uv run uvicorn defense.api:app          # 6. 화면 켜기
uv run python -m defense.eval_answers   # 7. 답변 15개로 판정 정확도와 시간 재기
uv run python -m defense.check_flow     # 8. 답변 고치기, 앞선 답변, 참고문헌 흐름 확인
```

6번을 실행한 뒤 브라우저에서 http://127.0.0.1:8000 을 엽니다. 서버를 끄면 심문 기록은 지워집니다.

`logs/calls.csv`에 단계별 시간과 토큰 수가 남습니다.

7번은 `--limit 1`을 붙여 한 문제만 먼저 돌려 보세요. `--baseline`을 붙이면 같은 모델에 논문을 통째로 넣은 비교군을 잽니다.
비교군과 문서를 똑같이 맞춰 재려면 우리 방식에 `--same-docs`를 붙입니다.
비교군은 문제마다 약 9.5만 토큰을 보내므로, 공용 Endpoint에서 돌려도 되는지 강사님께 먼저 확인하세요.
문제별 결과는 `logs/eval_날짜_방식.csv`에, 여러 번 잰 요약은 `logs/eval_summary.csv`에 쌓입니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `defense/papers.py` | 기본 논문 목록. 화면에서 논문을 올리면 `data/library.json`이 대신 쓰이고, 그 파일을 지우면 기본 목록으로 돌아옵니다 |
| `defense/ingest.py` | Docling으로 PDF와 표를 읽고, 쪽 번호를 붙여 청크로 나눕니다 |
| `defense/retrieval.py` | 벡터 검색과 BM25를 RRF로 합친 뒤 리랭커로 정렬합니다 |
| `defense/questions.py` | 공통 질문 3개와 맞춤 질문 2개를 만듭니다 |
| `defense/judge.py` | 답변에서 주장을 뽑아 근거와 대조합니다. 판정 프롬프트가 여기 있습니다 |
| `defense/evidence.py` | 근거 문장이 논문에 실제로 있는지 확인하고 쪽수를 붙입니다 |
| `defense/graph.py` | LangGraph 흐름과 반복 횟수 |
| `defense/interview.py`, `report.py` | 터미널 심문과 진단 보고서 |
| `defense/api.py`, `static/` | FastAPI 주소와 화면 3개 |
| `defense/library.py` | 화면에서 올린 PDF를 저장하고 색인을 새로 만듭니다 |
| `defense/models.py`, `config.py` | 모델 연결과 설정값 |
| `data/search_questions.json` | 검색 확인용 질문과 정답 쪽 |
| `data/eval_answers.json`, `defense/eval_answers.py` | 평가용 답변 15개(초안)와 채점 코드 |
| `tasks/` | 3-file system 방식의 요구사항(PRD)과 작업 목록 |
| `tests/` | 쪽수와 판정 흐름이 맞는지 확인합니다 (`uv run pytest`) |

## 알아 둘 점

- 화면에 보이는 쪽수는 졸업 논문에 **인쇄된 쪽수**입니다. PDF 쪽수는 여기에 16을 더한 값입니다. 참고문헌은 PDF 쪽수입니다.
- 차례, 초록, 참고문헌 목록, 참고문헌 논문의 부록은 색인하지 않습니다.
- 처음 `build_index`를 실행하면 Docling이 Hugging Face에서 모델을 내려받고 174쪽을 읽습니다. 읽은 결과는 `data/parsed`에 남아서 두 번째부터는 바로 끝납니다. 논문을 새로 읽으려면 그 폴더를 지우세요.
- 그림과 수식의 내용은 읽지 않습니다.
- 근거를 못 찾은 주장이 하나라도 남으면 답변 전체를 `근거 없음`으로 판정합니다.

## 팀 작업

[진행 현황](docs/STATUS.md)에서 오늘 할 일을 확인하고 [협업안](CONTRIBUTING.md)에 따라 develop에서 작업 브랜치를 만듭니다.
