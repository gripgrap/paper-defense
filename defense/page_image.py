"""논문 쪽을 그림으로 만들고 근거 문장에 색을 칠합니다."""
import unicodedata
from functools import lru_cache

import pymupdf

COLORS = {"bad": (0.973, 0.80, 0.74), "good": (0.78, 0.87, 0.97)}     # 어긋남은 붉은색, 일치는 파란색
WIDTH = 1116        # 화면에 보이는 폭의 두 배


def _letters(text: str) -> str:
    """띄어쓰기, 줄바꿈 하이픈, 표의 칸 구분을 무시하고 글자와 숫자만 남깁니다."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).lower() if ch.isalnum())


def find_words(page: pymupdf.Page, quote: str) -> list[pymupdf.Rect]:
    """인용문이 있는 자리를 줄마다 사각형 하나로 돌려줍니다. 못 찾으면 빈 목록입니다."""
    target, joined, owners = _letters(quote), "", []
    words = page.get_text("words")
    for i, word in enumerate(words):
        letters = _letters(word[4])
        joined += letters
        owners += [i] * len(letters)
    start = joined.find(target) if target else -1
    if start < 0:
        return []
    lines: list[pymupdf.Rect] = []
    for i in sorted(set(owners[start:start + len(target)])):
        box = pymupdf.Rect(words[i][:4])
        middle = (box.y0 + box.y1) / 2
        if lines and lines[-1].y0 <= middle <= lines[-1].y1 and box.x0 >= lines[-1].x0:
            lines[-1] |= box
        else:
            lines.append(box)
    return lines


@lru_cache(maxsize=64)
def render(path: str, page_index: int, quote: str, tone: str, full: bool, mtime: float = 0) -> tuple[bytes, bool, float]:
    """(PNG, 근거 줄을 찾았는지, 색칠한 줄 가운데의 높이 비율 0~1). 못 찾으면 색 없이 그리고 비율은 0입니다.

    쪽 전체를 그리되 좌우는 글이 있는 곳까지만 잘라서 글자가 화면에서 크게 보이게 합니다. full이면 표지처럼 자르지 않습니다.
    mtime은 쓰지 않지만 저장해 두는 기준에 들어가서, 같은 이름의 PDF가 바뀌면 새로 그립니다.
    """
    with pymupdf.open(path) as pdf:
        page = pdf[page_index]
        boxes = find_words(page, quote)
        for box in boxes:
            page.draw_rect(box + (-2, 0, 2, 0), color=None, fill=COLORS[tone], overlay=False)
        clip = page.rect
        lines = [line["bbox"] for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])]
        if lines and not full:      # 글이 없는 쪽은 그대로 그립니다
            clip = pymupdf.Rect(min(b[0] for b in lines) - 14, clip.y0, max(b[2] for b in lines) + 14, clip.y1) & page.rect
        top = 0.0
        if boxes:
            middle = (min(b.y0 for b in boxes) + max(b.y1 for b in boxes)) / 2
            top = (middle - clip.y0) / clip.height
        zoom = WIDTH / clip.width
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip).tobytes("png"), bool(boxes), top
