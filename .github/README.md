# PR 검토와 자동 검사

기능 변경은 develop으로, 제출 후보는 main으로 PR을 보낸다. 기본 브랜치가 main이므로 기능 PR을 열 때 대상 브랜치를 확인한다.

- [pull_request_template.md](pull_request_template.md)는 핵심 변경 사항을 1~3개 글머리표로 요약하고 변경 범위와 검증 결과를 남기는 양식이다.
- [workflows/ci.yml](workflows/ci.yml)은 두 브랜치로 향하는 PR과 push에서 Windows와 Python 3.12로 의존성 설치, 문법 검사, 비통합 테스트를 실행한다.

실제 PDF 통합 테스트와 모델 호출은 [테스트 안내](../tests/README.md)에 따라 별도로 확인한다.
