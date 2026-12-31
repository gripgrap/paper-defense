# 논문 디펜스 심문관

논문 심사를 앞둔 대학원생이 다섯 가지 질문에 답하고, 논문과 어긋난 부분을 원문에서 확인한 뒤 다시 답하는 모의 심사 도구입니다.

[실행하기](#처음-실행하기) · [시연하기](#발표-시연) · [평가 결과](#검증-결과) · [서비스 구조](#사용-흐름과-구조) · [파일 안내](#저장소-안내) · [개발 참여](#코드-작성-전-확인할-것)

> **연습 예시**
>
> “CoQA에는 대화가 약 2천 개 있습니다.”
>
> 심문관은 Chen(2018) 100쪽에서 **대화 약 8천 개, 질문·답변 12만 7천 쌍**이라고 적힌 문장을 보여 줍니다. 발표자는 숫자를 직접 대조해 답을 고칩니다.

심사가 끝나면 진단 보고서를 PDF로 저장하거나 보완할 질문만 다시 연습할 수 있습니다.

## 처음 실행하기

| 해 보려는 작업 | 필요한 환경 |
|---|---|
| 설치와 단위 테스트 | Git, Python 3.12, uv |
| 기본 논문 6편 준비와 파싱 | 첫 다운로드를 위한 인터넷 연결 |
| 질문 생성, 답변 판정, 보고서 작성 | 수업용 Furiosa 엔드포인트 접근 권한과 API 키 |

화면과 검색 서버는 로컬에서 실행합니다. 모델 호출 시 답변과 문서 일부가 전송되므로 전송 권한이 있는 자료만 사용하세요.

### 1. 설치하기

Windows PowerShell 기준입니다. 제출 ZIP을 받았다면 압축을 풀고 `pyproject.toml`이 있는 폴더에서 `uv sync`부터 실행하세요.

```powershell
git clone https://github.com/gripgrap/paper-defense.git
cd paper-defense
uv sync --locked
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

### 2. API 키 없이 확인하기

```powershell
uv run --locked pytest -q -m "not integration" --strict-markers
```

기본 학위논문과 참고문헌 다섯 편을 내려받아 PDF 쪽수와 표 추출까지 검사하려면 이어서 실행하세요.

```powershell
uv run python -m defense.download
uv run python -m defense.build_index --dry-run
uv run pytest -q -m integration -rs
```

첫 실행에는 Docling 모델도 내려받습니다. 파싱 결과는 `data/parsed/`에 저장됩니다.

### 3. 실제 모델 연결하기

로컬 `.env`에 `RNGD_API_KEY`를 입력하세요. 색인은 처음 실행할 때와 문서 또는 임베딩 설정을 바꿀 때 만듭니다.

```powershell
uv run python -m defense.check_api
uv run python -m defense.build_index
uv run uvicorn defense.api:app
```

서버가 시작되면 [모의 심사 화면](http://127.0.0.1:8000)을 엽니다. [API 명세](http://127.0.0.1:8000/docs)도 확인할 수 있습니다. 터미널에서는 `uv run python -m defense.interview`로 연습합니다.

### 발표 시연

서버가 이미 실행 중이면 먼저 종료하세요. 기본 논문으로 시연할 때 다음 명령을 사용하면 매번 같은 순서로 질문합니다. 검색과 판정은 실제 모델이 수행합니다.

```powershell
$env:DEFENSE_REHEARSAL="1"
uv run uvicorn defense.api:app
```

- **질문 순서**  방해 문장 → SQuAD 성능 → 검색 문서 수 → CoQA 규모 → 사용자 평가
- **직접 올린 PDF**  사용자 문서 목록이 있으면 해당 문서에서 질문을 생성합니다.
- **시연 종료**  서버를 종료한 뒤 같은 터미널에서 `$env:DEFENSE_REHEARSAL="0"`을 실행합니다.

## 검증 결과

기존 15문항에서는 세 번 모두 **15개 중 13개**의 판정과 근거가 맞았습니다. 10번은 세 번 모두 판정이 맞았지만 다른 쪽을 인용했습니다.

신규 15문항과 참고문헌 반례 10문항을 더한 뒤 **같은 40문항을 3회** 평가했습니다. [측정 당시 코드](https://github.com/gripgrap/paper-defense/tree/7806bf9)에서 GPT-OSS-120B와 Gemma로 첫 답변 120건을 확인한 결과입니다.

| 지표 | 결과 |
|---|---:|
| 판정 정답 | 114/120 |
| 판정과 근거 기준 모두 충족 | 110/120 |
| 모순 탐지 | 31/33 |
| 잘못된 추궁 | 0건 |
| 평균 응답 시간 | 8.14초 |
| 10초 이내 응답 | 102/120 |

- **잘못된 추궁**은 정답이 ‘일치’ 또는 ‘근거 없음’인 답변에 ‘모순’이나 ‘참고문헌과 다름’ 판정을 내린 경우입니다. 맞는 답을 모호하다고 본 4건은 별도로 집계했습니다.
- **응답 시간**은 세 평가를 병렬로 실행하며 화면도 사용한 조건에서 측정했습니다.
- [시연 설정과 보고서 처리 변경](https://github.com/gripgrap/paper-defense/pull/15) 이후 전체 40문항은 재측정하지 않았습니다.

## 사용 흐름과 구조

1. **준비** — 기본 영어 학위논문 1편과 참고문헌 5편을 사용하거나 화면에서 문서를 등록합니다.
2. **심문** — 답변에서 주장을 추출하고 논문 근거를 찾습니다. 일치, 모순, 참고문헌과 다름, 근거 없음으로 구분해 필요하면 다시 질문합니다.
3. **진단** — 답변과 근거 문장, 쪽수를 함께 보고 수정할 내용을 확인합니다. 서버를 종료하면 심문 기록이 사라집니다.

```text
논문 PDF → Docling 문단·표 추출 → 쪽수 포함 청크 → Chroma 색인
사용자 답변 → FastAPI → LangGraph → 주장별 검색 → 근거 확인 → 판정
                                      ↑              │
                                      └── 재검색 ────┘
```

| 단계 | 기본 구성 |
|---|---|
| 임베딩과 검색 | Qwen3-Embedding-8B · Chroma 벡터 검색과 BM25 결과를 RRF로 결합 |
| 근거 정렬 | Qwen3-Reranker-8B |
| 질문 생성과 판정 | Furiosa Endpoint의 GPT-OSS-120B |
| 모순 재확인 | Gemma-4-31B |
| 화면 | FastAPI · HTML · CSS · JavaScript |

기본 주 논문 Chen(2018)은 **인쇄 쪽수 + 16**이 PDF 순번입니다. 참고문헌은 PDF 순번을 사용합니다. 그림과 수식 자체는 해석하지 않습니다.

## 성능 평가

기본 평가 명령은 [기존 15문항](data/eval_answers.json)을 사용합니다. 실제 모델을 호출하므로 한 문항으로 연결을 먼저 확인하세요.

```powershell
uv run python -m defense.eval_answers --limit 1
uv run python -m defense.eval_answers
```

화면에서 PDF를 교체했다면 `data/library.json`을 별도 위치에 백업해 두고 기본 문서로 색인을 다시 만드세요. 평가 중에는 다른 호출 로그가 섞이지 않도록 합니다.

<details>
<summary>검색 조건과 모델별 속도 비교</summary>

- **판정** — 판정과 정답 쪽의 실제 인용이 모두 맞아야 정답입니다. 근거 없음은 판정만 봅니다. 목표는 12/15 이상, 일치 답변을 모순으로 판정한 건수 0/5입니다.
- **검색과 흐름** — 검색 질문 5개로 검색 방식 3종을 비교합니다. 재답변, 앞선 답변, 참고문헌 흐름은 별도 확인합니다.
- **속도 비교** — 기본적으로 `--fast`는 주장 추출과 검색어 바꾸기만 짧게 처리합니다. 판정과 모순 재확인은 그대로입니다. 결과는 `ours-fast`로 따로 쌓입니다. GPT-OSS-20B는 이 옵션이 없어도 늘 짧게 생각합니다.
- **모순 재확인** — `check_recheck`는 정답 근거를 준 뒤 재확인 모델이 모순 5개와 일치 5개를 가르는지만 봅니다.
- **검색 실험 재현** — `.env`에서 `DEFENSE_MAIN_FIRST=1`, `DEFENSE_LINK_TABLES=1`, `DEFENSE_SOURCE_SCOPE=1`로 본문 우선 검색, 표 연결, 지정 문헌 제한을 켭니다. 기존 `RNGD_CHECK_MODEL`이 있으면 Gemma 기본값을 덮어쓰므로 확인하세요.
- **근거 확인 비교** — 위 조건을 고정하고 `RNGD_FAST_EVIDENCE=0`(기본)과 `1`(low)로 각각 `uv run python -m defense.eval_answers --fast`를 실행합니다. 화면에서는 `RNGD_FAST=1`도 설정하고 서버를 재시작하세요. 두 실행 모두 `ours-fast`이므로 호출 기록에서 근거 확인의 `(low)` 표기를 확인하세요.

</details>

<details>
<summary>실패 원인 추적과 단계별 검사 명령</summary>

| 확인할 항목 | 실행 명령 |
|---|---|
| 모순 재확인 모델만 비교 | `uv run python -m defense.check_recheck` |
| 1번 문항의 실패 단계 | `uv run python -m defense.check_steps 1` |
| 검색 방식별 근거 적중 | `uv run python -m defense.eval_search` |
| 재답변과 참고문헌 처리 | `uv run python -m defense.check_flow` |

- **틀린 단계 찾기** — `check_steps 문제번호`는 주장 추출, 검색, 근거 확인을 따로 세 번씩 돌려 어디에서 틀리는지 보여 줍니다.
- **기록** — 단계별 시간과 토큰은 `logs/calls.csv`, 문항별 결과는 `logs/eval_날짜_방식.csv`, 실행 요약은 `logs/eval_summary.csv`에 남습니다. 커밋, 모델, 문서 범위, 오류 수를 함께 기록합니다.
- **전체 입력 비교** — `eval_answers --baseline`은 문항당 약 9.5만 토큰을 보내므로 공용 Endpoint 사용 승인을 먼저 확인합니다. 같은 3편으로 비교하려면 RAG 쪽에 `--same-docs`를 사용합니다.

</details>

### 평가 결과 분석

[분석 도구 사용법](analysis/README.md)에서 문항별 CSV 비교와 12월 29일 호출 기록 분석 방법을 확인할 수 있습니다. 로컬에서 HTML 보고서를 생성하며 모델을 다시 호출하지 않습니다. 파일명이 같은 `ours-fast`도 커밋에 따라 근거 확인 설정이 다르므로 비교 전 로그를 확인하세요.

## 개발 과정과 다음 과제

[요구사항](tasks/prd-논문디펜스심문관.md) → [작업 목록](tasks/tasks-prd-논문디펜스심문관.md) → [실행과 검증 기록](docs/STATUS.md) 순서로 개발 과정을 남겼습니다. 초기 문서의 일정과 체크 상태는 작성 당시 기준입니다.

- **1~5단계** 논문 파싱, 검색, 판정, 재질문과 화면을 구현했습니다.
- **6단계** RNGD 두 장에 GPT-OSS-20B를 직접 서빙하고, 실제 심문은 수업용 120B 엔드포인트에 연결했습니다.
- **7단계** 본문 우선 검색, 표 연결, 지정 문헌 검색을 비교했습니다. 같은 40문항을 조건당 한 번 평가했을 때 표 연결만으로는 28건 그대로였고, 지정 문헌에서 원래 질문을 먼저 검색하는 조합은 36건이었습니다.
- **8~9단계** 전체 심문과 보고서 저장을 확인하고 시연 영상과 발표자료를 준비했습니다.

다음 검증 대상은 한국어 논문의 쪽수 정확도, 짧은 정답과 모호한 답의 구분, 자동 생성 질문의 전제입니다.

## 저장소 안내

| 위치 | 먼저 확인할 내용 |
|---|---|
| [defense](defense/README.md) | PDF 준비, 검색과 판정, 브라우저 화면, 보고서 생성 |
| [data](data/README.md) | 평가 입력과 정답 쪽수의 기준 |
| [analysis](analysis/README.md) | 실행 로그에서 실패 문항을 찾고 결과를 비교하는 방법 |
| [tests](tests/README.md) | 변경한 기능에 맞는 테스트와 실행 조건 |
| [docs](docs/README.md) · [tasks](tasks/README.md) | 실험 기록, 초기 요구사항과 작업 계획 |
| [.github](.github/CONTRIBUTING-CI.md) | PR 양식과 자동 검사 |

## 코드 작성 전 확인할 것

1. [협업 규칙](CONTRIBUTING.md)에서 브랜치, [이름과 주석 규칙](CONTRIBUTING.md#코드-작성과-이름-규칙)을 읽습니다. AI와 작업할 때는 [공통 지침](AGENTS.md)도 확인합니다.
2. [진행 현황](docs/STATUS.md)과 [작업 목록](tasks/tasks-prd-논문디펜스심문관.md)에서 하위 작업 하나를 고르고 팀에 작업 번호와 수정할 파일을 공유합니다.
3. [파일 안내](#저장소-안내)에서 담당 파일과 관련 테스트를 찾고 최신 `develop`에서 `Feat/기능명` 브랜치를 만듭니다.

## 자동 검사와 팀 협업

[CI 결과](https://github.com/gripgrap/paper-defense/actions/workflows/ci.yml) · [검사 범위](.github/CONTRIBUTING-CI.md) · [PR 양식](.github/pull_request_template.md)

| 브랜치 | 용도 | PR 대상 |
|---|---|---|
| `main` | 기본 브랜치, 시연과 제출 | — |
| `develop` | 기능 통합과 검증 | `main` |
| `Feat/기능명` | 개별 작업 | `develop` |

개발 중에는 `develop`을 기본으로 사용했습니다. 제출 단계에는 저장소를 복제하면 검증된 코드를 바로 받도록 `main`으로 전환했습니다. **기능 PR을 만들 때는 대상을 `develop`으로 지정하세요.**

```powershell
git switch develop
git pull --ff-only origin develop
git switch -c Feat/eval-goldset
```

두 공용 브랜치에 직접 push하지 않습니다. API 키, 논문 원본, 원시 로그와 개인 자료는 커밋에서 제외하세요.

작업 브랜치는 병합 후 정리하되, 평가 기간 중에는 일부를 보관합니다. 실제 반영 내역은 [병합된 PR](https://github.com/gripgrap/paper-defense/pulls?q=is%3Apr+is%3Amerged)에서 확인하세요.

가천대학교 NPU 기반 RAG 미니프로젝트 · 3팀 심사숙고 · 2026. 12. 31.
