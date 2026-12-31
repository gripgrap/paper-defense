"""논문 쪽을 그림으로 만들고 근거 문장에 색을 칠합니다."""
import re
import unicodedata
from functools import lru_cache

import pymupdf

COLORS = {"bad": (0.973, 0.80, 0.74), "good": (0.78, 0.87, 0.97)}     # 어긋남은 붉은색, 일치는 파란색
WIDTH = 1116        # 화면에 보이는 폭의 두 배
PRINT_WIDTH = 1000  # A4 본문 폭(약 480pt)에 넣었을 때 약 150dpi


def _letters(text: str) -> str:
    """띄어쓰기, 줄바꿈 하이픈, 표의 칸 구분을 무시하고 글자와 숫자만 남깁니다."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).lower() if ch.isalnum())


def lost_exponents(page):
    """'2²⁴'가 '224'로 붙어 읽히는 숫자를 찾습니다."""
    found = set()
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            for a, b in zip(spans, spans[1:]):
                base, power = re.search(r"\d+$", a["text"]), re.match(r"\d+", b["text"])
                if base and power and b["size"] < a["size"] * 0.85:
                    found.add(base[0] + power[0])
    return found


@lru_cache(maxsize=64)
def exponents_on(path: str, page_index: int, mtime: float = 0) -> frozenset[str]:
    """그 쪽에서 지수가 붙어 읽힌 숫자. mtime은 render와 같이 PDF가 바뀌면 새로 읽게 하는 기준입니다."""
    with pymupdf.open(path) as pdf:
        return frozenset(lost_exponents(pdf[page_index])) if 0 <= page_index < len(pdf) else frozenset()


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


def _highlight(page: pymupdf.Page, quote: str, tone: str) -> list[pymupdf.Rect]:
    boxes = find_words(page, quote)
    for box in boxes:
        page.draw_rect(box + (-2, 0, 2, 0), color=None, fill=COLORS[tone], overlay=False)
    return boxes


def _lines(page: pymupdf.Page) -> list[pymupdf.Rect]:
    return [pymupdf.Rect(line["bbox"]) for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])]


def _text_sides(page: pymupdf.Page) -> tuple[float, float] | None:
    """글이 있는 곳의 왼쪽과 오른쪽 끝. 좌우 여백을 잘라 글자를 크게 보이게 할 때 씁니다."""
    lines = _lines(page)
    return (min(b.x0 for b in lines) - 14, max(b.x1 for b in lines) + 14) if lines else None


@lru_cache(maxsize=64)
def render(path: str, page_index: int, quote: str, tone: str, full: bool, mtime: float = 0) -> tuple[bytes, bool, float]:
    """(PNG, 근거 줄을 찾았는지, 색칠한 줄 가운데의 높이 비율 0~1). 못 찾으면 색 없이 그리고 비율은 0입니다.

    쪽 전체를 그리되 좌우는 글이 있는 곳까지만 잘라서 글자가 화면에서 크게 보이게 합니다. full이면 표지처럼 자르지 않습니다.
    mtime은 쓰지 않지만 저장해 두는 기준에 들어가서, 같은 이름의 PDF가 바뀌면 새로 그립니다.
    """
    with pymupdf.open(path) as pdf:
        page = pdf[page_index]
        boxes = _highlight(page, quote, tone)
        clip = page.rect
        sides = None if full else _text_sides(page)
        if sides:       # 글이 없는 쪽은 그대로 그립니다
            clip = pymupdf.Rect(sides[0], clip.y0, sides[1], clip.y1) & page.rect
        top = 0.0
        if boxes:
            middle = (min(b.y0 for b in boxes) + max(b.y1 for b in boxes)) / 2
            top = (middle - clip.y0) / clip.height
        zoom = WIDTH / clip.width
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip).tobytes("png"), bool(boxes), top


@lru_cache(maxsize=64)
def render_around(path: str, page_index: int, quote: str, tone: str, mtime: float = 0) -> bytes | None:
    """보고서용 그림. 쪽 전체는 너무 길어서 색칠한 줄 위아래만 잘라 냅니다. 줄을 못 찾으면 None입니다."""
    with pymupdf.open(path) as pdf:
        page = pdf[page_index]
        boxes = _highlight(page, quote, tone)
        if not boxes:
            return None
        left, right = _text_sides(page)
        top, bottom = min(b.y0 for b in boxes), max(b.y1 for b in boxes)
        top, bottom = top - 75, bottom + 55
        for line in _lines(page):       # 경계에 걸친 줄은 반만 보이지 않게 통째로 넣습니다
            if line.y0 < top < line.y1:
                top = line.y0 - 2
            if line.y0 < bottom < line.y1:
                bottom = line.y1 + 2
        clip = pymupdf.Rect(left, top, right, bottom) & page.rect
        zoom = PRINT_WIDTH / clip.width
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip).tobytes("png")
