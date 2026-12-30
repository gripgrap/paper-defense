"""진단 보고서를 A4 PDF로 만듭니다. 글은 pymupdf의 Story로 놓고 DocumentWriter로 씁니다.

질문, 답변, 논문 문장은 모두 html.escape를 거친 뒤 HTML에 넣습니다. 모델과 사용자가 쓴 글이 태그로 읽히면 안 됩니다.
"""
import html
import io
import re
from collections.abc import Callable
from pathlib import Path

import pymupdf

from .evidence import location
from .report import (FIRST_TRY, FIXED, FRAME_NOTE, TRANSLATION_NOTE, correction_text, describe_turn, needs_work,
                     report_items, where)

PAGE = pymupdf.paper_rect("a4")
BODY = PAGE + (56, 56, -56, -56)
GAP = 16        # 덩어리 사이 간격(pt)
_HANGUL = re.compile("[가-힣]")

# 한글 굵은 글씨가 있는 글꼴. 없으면 MuPDF 기본 글꼴로 쓰는데, 한글이 굵게 나오지 않습니다
_FONTS = [(Path("C:/Windows/Fonts"), "malgun.ttf", "malgunbd.ttf"),
          (Path("/usr/share/fonts/truetype/nanum"), "NanumGothic.ttf", "NanumGothicBold.ttf")]

_CSS = """
body{margin:0;font-family:K,sans-serif;font-size:10.5pt;line-height:1.6;color:#16202B}
p{margin:0}
h1{font-size:20pt;line-height:1.3;font-weight:bold;margin:0}
h2{font-size:13pt;line-height:1.45;font-weight:bold;margin:2pt 0 0}
h3{font-size:11.5pt;line-height:1.45;font-weight:bold;margin:0}
.paper{margin:6pt 0 0;color:#52606D}
.lead{margin:2pt 0 0;font-size:12pt}
.section{font-size:15pt;font-weight:bold;margin:0 0 8pt}
.head{font-size:9.5pt;color:#52606D}
.bad{color:#A63D1F;font-weight:bold}
.ok{color:#1F4E8C;font-weight:bold}
.label{margin:6pt 0 0;font-size:8.5pt;color:#52606D}
.note{margin:6pt 0 0;font-size:9pt;color:#52606D}
.quote{margin:2pt 0 0;padding:6pt 8pt;border:0.75pt solid #BCC5CF}
.advice{margin-top:14pt;padding:8pt 10pt;background-color:#F4F6F8}
.advice b{display:block}
.advice ol{margin:2pt 0 0;padding-left:16pt}
.where{color:#52606D}
.source{margin:3pt 0 0;font-size:9pt;line-height:1.5;color:#52606D}
.blank{color:#1F4E8C;font-weight:bold}
.rule{border-top:0.75pt solid #D5DBE2;padding-top:12pt}
.record{font-size:9pt;color:#52606D}
"""

FigureMaker = Callable[[dict, str], bytes | None]


def _esc(text) -> str:
    """MuPDF는 word-break:keep-all을 몰라서 한글 낱말 가운데서 줄을 바꿉니다.
    한글이 든 낱말을 nowrap으로 묶어 낱말 사이에서만 바꾸게 합니다. 긴 주소 같은 낱말은 넘치지 않게 그대로 둡니다."""
    words = html.escape(str(text or "")).split()
    return " ".join(f'<span style="white-space:nowrap">{w}</span>' if _HANGUL.search(w) and len(w) <= 24 else w
                    for w in words)


def _fonts() -> tuple[str, list[Path]]:
    for folder, regular, bold in _FONTS:
        if (folder / regular).is_file() and (folder / bold).is_file():
            return (f"@font-face{{font-family:K;src:url({regular})}}"
                    f"@font-face{{font-family:K;src:url({bold});font-weight:bold}}"), [folder]
    return "", []


class _Writer:
    """덩어리를 차례로 놓습니다. 남은 자리에 다 들어가지 않는 덩어리는 다음 쪽에서 시작합니다.
    그래서 제목만 쪽 끝에 남거나 그림이 쪽 경계에서 잘리지 않습니다. 한 쪽보다 긴 덩어리만 나뉩니다."""

    def __init__(self, archive: pymupdf.Archive, css: str):
        self.buffer = io.BytesIO()
        self.writer = pymupdf.DocumentWriter(self.buffer)
        self.archive, self.css = archive, css
        self.device, self.y = None, BODY.y0

    def _new_page(self) -> None:
        if self.device is not None:
            self.writer.end_page()
        self.device, self.y = self.writer.begin_page(PAGE), BODY.y0

    def add(self, body: str) -> None:
        story = pymupdf.Story(body, user_css=self.css, archive=self.archive)
        _, filled = story.place(pymupdf.Rect(0, 0, BODY.width, 100000))
        height = pymupdf.Rect(filled).y1
        story.reset()
        fits = self.y + GAP + height <= BODY.y1
        if self.device is None or (not fits and height <= BODY.height):
            self._new_page()
        elif self.y > BODY.y0:
            self.y += GAP
        more = True
        while more:
            more, filled = story.place(pymupdf.Rect(BODY.x0, self.y, BODY.x1, BODY.y1))
            story.draw(self.device)
            self.y = pymupdf.Rect(filled).y1
            if more:
                self._new_page()

    def close(self) -> bytes:
        self.writer.end_page()
        self.writer.close()
        return self.buffer.getvalue()


def _answers(item: dict) -> str:
    if item["first_answer"] == item["last_answer"]:
        return f'<p class="label">답변</p><p>{_esc(item["last_answer"])}</p>'
    return (f'<p class="label">처음 답변</p><p>{_esc(item["first_answer"])}</p>'
            f'<p class="label">마지막 답변</p><p>{_esc(item["last_answer"])}</p>')


def _evidences(item: dict, turns: list[dict]) -> list[dict]:
    """판정을 이끈 근거를 먼저, 이어서 다른 답변의 근거를 나온 차례대로. 같은 쪽의 같은 문장은 한 번만 넣습니다."""
    found = [item["evidence"]] if item["evidence"] else []
    for turn in turns:
        for f in turn["findings"]:
            if f["evidence"]:
                e = f["evidence"]
                found.append({"relation": f["relation"], "paper_id": e.get("paper_id", ""), "page": e["page"],
                              "quote": e["quote"], "location": location(e)})
    unique = {}
    for e in found:
        unique.setdefault((e["paper_id"], e["page"], e["quote"]), e)
    return list(unique.values())


def _figure_block(evidence: dict, name: str, archive: pymupdf.Archive, figure: FigureMaker) -> str:
    image = figure(evidence, "good" if evidence["relation"] == "일치" else "bad")
    shown = f'<p class="quote">“{_esc(evidence["quote"])}”</p>'
    if image:
        archive.add(image, name)
        # 높이를 적지 않으면 MuPDF가 자리를 그림보다 낮게 잡아 아래 글과 겹칩니다
        size = pymupdf.Pixmap(image)
        shown = f'<img src="{name}" style="width:{BODY.width:.1f}pt;height:{BODY.width * size.h / size.w:.1f}pt">'
    return f'<p class="label">근거 · {_esc(evidence["location"])}</p>{shown}'


def _guide(item: dict) -> str:
    """보고서 md의 guide_lines와 같은 내용입니다."""
    guide = item["guide"]
    if guide is None:
        return f'<div class="advice"><b>이렇게 답하세요</b>{_esc(item["advice"])}</div>'
    tips = "".join(f"<li>{_esc(tip)}</li>" for tip in guide["tips"])
    body = f"<ol>{tips}</ol>"
    if guide.get("correction"):
        body += f'<p class="label">바로잡을 부분</p><p>{_esc(correction_text(guide["correction"]))}</p>'
    if guide["frame"]:
        frame = " ".join(f'<span class="blank">{_esc(p["text"])}</span>' if p["blank"] else _esc(p["text"])
                         for p in guide["frame"])
        body += f'<p class="label">답변 틀</p><p>{frame}</p><p class="note">{FRAME_NOTE}</p>'
    if guide["sentences"]:
        body += '<p class="label">답변에 쓸 논문 문장</p>'
        if guide["frame"]:
            body += f'<p class="note">{TRANSLATION_NOTE}</p>'
        body += "".join(f'<p class="source">“{_esc(s["quote"])}” <span class="where">({_esc(s["location"])})</span></p>'
                        for s in guide["sentences"])
    return f'<div class="advice"><b>이렇게 답하세요</b>{body}</div>'


def _item_blocks(item: dict, turns: list[dict], archive: pymupdf.Archive, figure: FigureMaker) -> list[str]:
    tone = "ok" if item["tag"] in (FIXED, FIRST_TRY) else "bad"
    head = (f'<div class="rule"><p class="head"><span class="{tone}">{_esc(item["tag"])}</span>'
            f' · 질문 {item["number"]} · {_esc(item["topic"])}</p><h2>{_esc(item["question"])}</h2>'
            f'{_answers(item)}<p class="label">근거 위치</p><p>{_esc(where(item))}</p>')
    if item["partial"]:
        head += '<p class="note">중요한 내용만 확인했습니다. 답변의 나머지는 직접 확인하세요.</p>'
    head += "</div>"
    # 그림은 하나씩 따로 놓아 쪽 경계에서 잘리지 않게 합니다.
    # '이렇게 답하세요'는 마지막 그림(그림이 없으면 제목 덩어리)에 붙여 다음 쪽 맨 위에 홀로 남지 않게 합니다
    blocks = [head] + [_figure_block(e, f"q{item['number']}-{n}.png", archive, figure)
                       for n, e in enumerate(_evidences(item, turns), 1)]
    if item["tag"] != FIRST_TRY:
        blocks[-1] += _guide(item)
    return blocks


def _record_lines(turn: dict) -> str:
    """보고서 md와 같은 줄을 씁니다. 들여쓴 정도만 여백으로 바꿉니다."""
    rows = []
    for line in describe_turn(turn):
        depth = (len(line) - len(line.lstrip(" "))) // 2
        text = line.strip()
        if text.startswith("- "):
            depth, text = depth + 1, text[2:]
        rows.append(f'<p class="record" style="margin-left:{depth * 10}pt">{_esc(text)}</p>')
    return "".join(rows)


def _turn_block(turn: dict, n: int) -> str:
    asked = f'<p class="label">심문관</p><p>{_esc(turn["prompt"])}</p>' if n else ""
    name = "처음 답변" if n == 0 else f"다시 한 답변 {n}"
    return f'{asked}<p class="label">{name}</p><p>{_esc(turn["answer"])}</p>{_record_lines(turn)}'


def make_pdf(paper_title: str, history: list[dict], figure: FigureMaker) -> bytes:
    """figure(근거, 색)는 색칠한 줄 주변 그림(PNG)을 돌려주고, 줄을 못 찾으면 None을 돌려줍니다."""
    css, folders = _fonts()
    archive = pymupdf.Archive()
    for folder in folders:
        archive.add(str(folder))
    out = _Writer(archive, css + _CSS)
    items = report_items(history)
    out.add(f'<h1>진단 보고서</h1><p class="paper">{_esc(paper_title)}</p>'
            f'<p class="lead">답변 {len(items)}개 중 {sum(map(needs_work, items))}개를 더 준비해야 합니다</p>')
    for item in items:
        for block in _item_blocks(item, history[item["number"] - 1]["turns"], archive, figure):
            out.add(block)
    for number, item in enumerate(history, 1):
        for n, turn in enumerate(item["turns"]):
            body = _turn_block(turn, n)
            if n == 0:      # 질문 제목은 첫 답변과 함께 놓아 쪽 끝에 홀로 남지 않게 합니다
                body = f'<div class="rule"><h3>{number}. {_esc(item["question"])}</h3>{body}</div>'
            if number == 1 and n == 0:
                body = f'<p class="section">심문 기록</p>{body}'
            out.add(body)
    doc = pymupdf.open("pdf", out.close())
    doc.set_metadata({"title": f"진단 보고서 - {paper_title}"})
    doc.subset_fonts()
    return doc.tobytes(garbage=4, deflate=True)
