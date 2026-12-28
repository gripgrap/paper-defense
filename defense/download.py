"""논문 PDF를 원문 주소에서 내려받습니다.

실행: uv run python -m defense.download
"""
import requests

from .config import settings
from .papers import DEFAULT_PAPERS


def main() -> None:
    settings.papers_dir.mkdir(parents=True, exist_ok=True)
    for paper in DEFAULT_PAPERS:
        path = settings.papers_dir / paper.filename
        if path.exists():
            print(f"이미 있음  {paper.filename}")
            continue
        response = requests.get(paper.url, timeout=60)
        response.raise_for_status()
        if not response.content.startswith(b"%PDF"):
            raise SystemExit(f"PDF가 아닌 파일을 받았습니다: {paper.url}")
        path.write_bytes(response.content)
        print(f"받음       {paper.filename}")


if __name__ == "__main__":
    main()
