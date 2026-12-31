# 논문 디펜스 심문관 협업 규칙

[진행 현황](docs/STATUS.md)에서 현재 우선순위를 확인하고 [작업 목록](tasks/tasks-prd-논문디펜스심문관.md)의 하위 번호로 작업을 나눈다.

## 브랜치 운영

개발 중에는 기능 통합을 위해 `develop`을 기본으로 사용했다. 제출 단계부터는 검증된 버전을 먼저 볼 수 있도록 `main`을 기본으로 둔다. 기능 PR은 대상을 `develop`으로 직접 지정한다. 병합 순서는 `Feat/기능명 → develop → main`이다.

| 브랜치 | 용도 | 병합 조건 |
|---|---|---|
| main | 기본 브랜치 · 시연 및 제출 버전 | 형상관리 담당자가 develop에서 PR을 열고 전체 흐름 확인 후 merge commit으로 병합 |
| develop | 기능 통합 | 작업 PR에 작성자 외 1명이 확인하고 테스트를 통과하면 병합 |
| Feat/기능명 | 작은 작업 하나 | 최신 develop에서 분기하고 develop으로 PR. 병합 후 삭제가 원칙 |

**제출 기간의 예외** — 평가자가 기능별 변경을 찾아볼 수 있도록 기존 작업 브랜치 일부를 보관한다. 브랜치의 끝 커밋은 병합 시점과 다를 수 있다. 실제 반영 범위는 [병합된 PR](https://github.com/gripgrap/paper-defense/pulls?q=is%3Apr+is%3Amerged)과 main을 기준으로 확인한다.

초기 등록 이후 main과 develop 직접 push, 강제 push 금지. 브랜치 이름은 대소문자를 지켜 `Feat/eval-goldset`, `Feat/npu-probe`, `Feat/evidence-panel`처럼 쓴다. 보호 설정이 가능한 요금제에서는 두 브랜치에 PR 필수, 승인 1명, 강제 push 및 삭제 금지를 설정한다. 무료 비공개 저장소에서는 팀이 PR 기록으로 확인한다.

## 매 작업 순서

1. [PRD](tasks/prd-논문디펜스심문관.md)와 작업 번호를 확인하고 담당 파일을 공유한다. 기획 변경은 먼저 합의한다.
2. Python 3.12와 uv를 사용한다. 최초 설치는 `uv sync --locked`로 한다. .env가 없을 때만 .env.example을 복사하고 개인 키를 로컬에서 입력한다.
3. 예시처럼 본인 작업에 맞춰 브랜치와 파일명을 바꾼다.

```powershell
git switch develop
git pull --ff-only origin develop
git switch -c Feat/eval-goldset
# 원문을 확인한 뒤 합의한 항목만 수정
uv run --locked pytest -q
git add -- data/eval_answers.json
git diff --cached
git commit -m "test: 7.1 평가 정답의 허용 쪽수 보완"
git push -u origin Feat/eval-goldset
```

4. PR 대상이 develop인지 확인한다. **본문 첫머리에 핵심 변경과 영향을 글머리표 1~3개로 요약한다.** 이어서 작업 번호, 변경 이유, 테스트 결과와 미검증 사항을 적는다. 작업 중 develop이 변경되면 작업 브랜치에서 `git fetch origin` 후 `git merge origin/develop`으로 동기화한다. 충돌은 양쪽 작성자가 함께 해결하고 다시 테스트한다.
5. 팀원 확인 후 해당 작업만 목록에서 체크해 커밋한다. 병합한 뒤 원격 작업 브랜치를 지우고 로컬에서 아래 순서로 정리한다.

```powershell
git switch develop
git pull --ff-only origin develop
git branch -d Feat/eval-goldset
```

## 코드 작성과 이름 규칙

여러 사람과 AI가 작성해도 한 사람이 관리한 코드처럼 읽히도록 주변 파일의 용어, 함수 구조, 오류 처리 방식을 먼저 확인한다. 새 파일과 수정한 부분에 적용한다. 기존 공개 필드나 파일을 일괄 변경하지 않는다.

| 대상 | 규칙 | 예시 |
|---|---|---|
| Python | 공백 4칸, 모듈·함수·변수는 snake_case, 클래스는 PascalCase, 상수는 UPPER_SNAKE_CASE | `judge_claim`, `Paper`, `MAX_RETRIES` |
| JavaScript | 공백 2칸, 함수·변수는 camelCase, 기본 const, 재할당 시 let | `sessionId`, `renderReport()` |
| HTML·CSS | id와 클래스는 kebab-case, 사용자 입력과 논문 인용은 textContent로 표시 | `main-title` |
| API·데이터 | JSON 키는 snake_case, URL은 소문자 명사, 경로 변수는 snake_case | `/sessions/{session_id}/answers`, `paper_id` |
| 테스트 | 파일은 test_모듈명.py, 함수는 test_조건_기대결과 | `test_empty_answer_returns_error` |

Python의 새 공개 함수에는 매개변수와 반환 타입을 적는다. 파일은 UTF-8로 저장한다. JS 내부 변수로 변환하더라도 전송하는 키와 기존 CSV 열 이름은 유지한다.

### 주석과 문서화

- 팀 설명은 한국어로 간결하게 쓴다. API 필드, 모델명, 논문 인용은 원문을 유지한다.
- 코드만으로 알기 어려운 이유, 예외 조건, 단위를 해당 줄 바로 위에 적는다. 함수명으로 충분한 동작 설명이나 모든 줄의 해설은 생략한다.
- 입력과 반환값의 의미가 헷갈리면 함수 첫 줄의 문서 문자열에 적는다. 특히 PDF 순번과 인쇄 쪽수처럼 단위가 다른 값은 구분한다.
- 임시 조치는 `TODO(작업 번호)`에 해제 조건을 적는다. 작성자, 수정 이력, AI와의 대화는 Git과 PR에 남긴다.

예를 들어 `# 16을 뺀다`보다 아래 주석이 이 규칙을 다른 논문에 적용해도 되는지 판단하는 데 도움이 된다.

```python
# Chen(2018)은 앞부분 16쪽 이후부터 인쇄 쪽수가 시작된다.
printed_page = pdf_page - paper.page_offset
```

### AI 생성 코드 리뷰

- 새 유틸리티를 만들기 전에 같은 역할의 함수가 있는지 찾는다. 예를 들어 근거 인용 확인은 `defense/evidence.py`에서 시작한다.
- 현재 요구사항에 쓰이지 않는 옵션, 추상 클래스, 의존성, 임시 출력과 주석 처리한 코드는 제거한다. 무관한 파일의 포맷 변경은 섞지 않는다.
- 오류를 숨기는 빈 예외 처리, 실패를 정상 판정으로 바꾸는 기본값, 특정 평가 문항만 맞히는 분기를 금지한다.
- PR 작성자는 변경한 분기가 필요한 이유와 실패했을 때의 동작을 설명할 수 있어야 한다. 버그 수정은 가능하면 수정 전 실패하고 수정 후 통과하는 테스트로 보여준다.

## 검증과 AI 협업

Codex와 Claude Code 공통 지침은 [AGENTS.md](AGENTS.md)에서만 수정한다. CLAUDE.md는 이 파일을 불러온다.

- PR 전에는 `uv sync --locked` 후 `uv run pytest -q -m "not integration" --strict-markers`를 실행한다. CI 실패 시 실패한 단계와 로그를 확인하고 같은 브랜치에 수정한다.
- PDF가 필요한 테스트에는 `@pytest.mark.integration`을 붙인다. README의 논문 준비 단계를 실행한 뒤 `uv run pytest -q -m integration -rs`로 확인한다. 건너뛴 테스트는 통과로 기록하지 않는다.
- PR 리뷰에서 이름 규칙과 수정 범위를 확인한다. CI는 Python 문법과 테스트를 확인하며 네이밍은 사람이 검토한다.

## 작업 경계와 공통 규칙

- 평가 담당은 data의 평가 JSON과 eval_*.py, 서버 담당은 config.py와 llm.py, 서비스 담당은 graph.py, judge.py, retrieval.py를 우선 관리한다. api.py와 static의 요청·응답 수정은 양쪽 담당자가 함께 확인한다.
- FastAPI의 /docs에서 요청과 응답을 확인한다. 판정 문자열, 쪽수 기준, CSV 열, 모델 설정, 색인 형식 변경 시 영향받는 테스트와 문서를 같은 PR에서 갱신한다. 임베딩이나 청킹 변경 시 색인을 다시 만든다.
- 커밋은 feat, fix, test, docs, chore 중 하나와 작업 번호 및 변경 내용을 기록한다. 의존성 변경은 pyproject.toml과 uv.lock을 함께 검토한다.
- AI에는 작업 한 건과 수정 가능 파일을 지정한다. 생성된 diff와 테스트 결과를 사람이 검토한다. 점수를 높이려고 정답을 프롬프트에 넣거나 검증 기준을 낮추지 않는다.
- .env, SSH 키, personal/, 논문 원본, 벡터 DB, 원시 로그는 커밋하지 않는다. 공유할 결과는 비밀값과 개인정보를 제거한 요약으로 docs에 남긴다.
- 매일 시작할 때 담당과 충돌 가능 파일을 공유하고 끝날 때 결과와 막힌 점을 기록한다. 시연 전 질문 생성부터 재답변과 보고서까지 확인한다.
