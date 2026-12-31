# 7.4 평가 결과 비교

기존 평가 CSV를 읽어 조건별 정확도와 응답 시간을 비교한다. 모델을 다시 호출하지 않는다.

| 파일 | 역할 |
|---|---|
| [results.py](results.py) | CSV 읽기, 비교 가능한 문항인지 확인, 지표 집계 |
| [report.py](report.py) | 두 실행 이상의 결과를 비교하는 HTML 보고서 생성 |
| [archive.py](archive.py) | 12월 28~29일 평가 기록과 모델 호출 로그 연결 |
| [archive.html](archive.html) | 공유 기록 분석 화면의 표와 그래프를 구성하는 템플릿 |

일반 비교는 `analysis.report`를 사용한다. 아래 당시 기록을 재현하려면 별도로 공유한 ZIP이 필요하다. 이 도구의 잘못된 추궁 집계는 일치 답변을 모순으로 본 경우만 센다. 참고문헌 차이까지 포함한 [40문항 평가](../README.md#검증-결과)와 집계 범위가 다르다.

## 12월 29일 공유 기록 재현

프로젝트 루트에서 아래 명령으로 당시의 [실험 분석](archive.py)을 재현한다.

```powershell
uv run --locked python -m analysis.archive "$HOME/Documents/카카오톡 받은 파일/평가기록.zip"
```

결과는 Git에서 제외한 `logs/analysis/1229/`에 생성된다. `report.html`은 대화형 보고서, `runs.csv`는 8회 이력, `items.csv`는 문항별 호출 경로, `steps.csv`는 단계별 시간, `comparison.csv`는 조건별 집계다. 원문 인용과 오류 메시지는 내보내지 않는다.

- 파일명에 기록된 시작 시각부터 calls.csv를 문항별 호출 수만큼 순서대로 연결한다. 각 묶음의 시작 단계와 누적 종료 시각(3초 허용), 요약 모델과 점수를 대조한다. 동시에 여러 평가를 기록한 로그는 이 방법으로 분리하지 않는다.
- 120B 주 모델에서 주장 추출·검색어 변경은 Low, 판정은 기본인지 확인하고 근거 확인의 (low) 표시로 분류한다. 20B의 자동 Low 적용 여부는 로그만으로 알 수 없어 미확인으로 표시한다.
- 10:38~10:45 교대 실행 4건만 같은 기준으로 묶는다. 17:44의 과거 채점은 그대로 둔다. 다른 압축본에 이날의 해설이 붙지 않도록 원본 체크섬을 확인한다. 새 실행은 아래 범용 비교기를 쓴다.

## 개별 상세 CSV 비교

기존 `defense.eval_answers`가 남긴 문항별 CSV를 읽어, 네트워크와 API 키 없이 브라우저에서 볼 수 있는 HTML 한 파일을 만든다. 평가 코드와 정답 JSON은 수정하지 않는다.

## 실행

프로젝트 루트에서 아래 예시의 파일명을 실제 상세 CSV 경로로 바꾼다. 실행명에는 모델, 설정, 필요하면 커밋을 적는다. 한 건만 볼 때는 두 번째 `--run`을 생략한다.

```powershell
uv run --locked python -m analysis.report --run "120B 기본" logs/basic.csv --run "120B Fast" logs/fast.csv
```

기본 출력은 `logs/analysis/report.html`이며 재실행하면 갱신된다. 별도 보존하려면 `--out logs/analysis/run-01.html`을 지정한다. 화면은 외부 스크립트나 웹 폰트를 사용하지 않는다.

## 입력과 해석

- [results.py](results.py)는 UTF-8 상세 CSV를 문항 ID로 정렬할 수 있게 읽고 집계한다. `eval_summary.csv`, `calls.csv`, 직접 서빙 부하 시험 CSV는 문항별 근거 채점 정보가 없어 대상에서 제외한다.
- [report.py](report.py)는 조건별 비율과 문항별 판정·시간을 나란히 표시한다. 원문 인용, 모델 설명, 오류 본문은 내보내지 않는다.
- 종합 점수는 당시 `correct_with_page`를 그대로 사용한다. 인용문 존재 비율은 전체 인용 중 해당 쪽에서 확인된 인용의 비율이다. 일치를 모순으로 판정한 경우만 잘못된 추궁으로 집계한다.
- 시간 평균·중앙값은 성공한 요청만 대상으로 한다. 오류는 전체 문항 수와 평균 호출 수에 포함하고 10초 이내 성공으로 세지 않는다.
- 문항 ID, 기대 판정, 허용 페이지가 다르면 비교를 중단한다. 문항 본문, 모델명, 커밋과 색인은 상세 CSV만으로 확인할 수 없으므로 별도로 대조한다. 일부 문항만 실행했다면 표본 수를 확인한다.
- 120B 기본과 Fast는 같은 커밋·색인에서 비교한다. 20B는 기본 실행도 low이므로 별도 운영 구성으로 표시한다. 정답 페이지가 바뀐 실행은 원본을 보존하고 같은 기준으로 검수한 뒤 비교한다.

## 검증

`uv run --locked pytest -q tests/test_analysis.py`로 오류 포함 분모, 근거 미달, 실행 순서, HTML 이스케이프, 서로 다른 정답 기준과 잘못된 입력을 검사한다.

## 12/29 오후 20B 추가 비교

```powershell
uv run python -m analysis.archive 평가기록.zip --afternoon eval_20b.zip --out logs/analysis/models
```

두 원본 ZIP을 로컬에서만 읽는다. models.csv는 14:26 직접 서빙 1회와 10:09·10:38·10:43 Endpoint Low 3회 비교다. 오류는 오답으로 포함하고 정상 평균에서만 제외한다. comparison.csv와 steps.csv는 기존 120B 교대 4회만 사용한다. items.csv의 진단은 호출 순서와 해당 기록에 대한 수동 원문 검토를 결합했다. 판정 미진입만으로 검색 실패를 확정할 수 없다. --afternoon을 생략하면 기존 8회만 표시한다.

[`__init__.py`](__init__.py)는 analysis를 Python 패키지로 정의한다.
