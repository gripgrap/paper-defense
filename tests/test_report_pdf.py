"""보고서 PDF: 글을 다시 뽑았을 때 한글과 특수 문자가 그대로인지 봅니다."""
import pymupdf
from test_api import answer, client  # noqa: F401  (client는 pytest fixture)

from defense.report_pdf import make_pdf


def _text(pdf: bytes) -> str:
    return "".join(page.get_text() for page in pymupdf.open("pdf", pdf))


def _history(answer_text: str) -> list[dict]:
    evidence = {"text": "", "quote": "Removing both features drops F1 to 59.4.", "role": "main", "title": "T",
                "page": 46, "paper_id": "p1", "place": "표 3.5", "chunk_id": "x"}
    turn = {"prompt": "질문1", "answer": answer_text, "verdict": "모순", "note": "", "partial": False, "no_claim": False,
            "trace": [], "findings": [{"claim": "주장", "relation": "어긋남", "reason": "이유.", "evidence": evidence}]}
    return [{"kind": "공통", "topic": "주제1", "question": "두 특징을 모두 빼면 어떻게 됩니까?", "basis": None,
             "turns": [turn], "advice": "표 3.5를 보고 고치세요."}]


def test_korean_and_markup_stay_as_text():
    pdf = make_pdf("논문 & <제목>", _history("<b>굵게</b> 답했고 A & B입니다"), lambda e, tone: None)
    text = " ".join(_text(pdf).split())
    assert "진단 보고서" in text and "답변 1개 중 1개를 더 준비해야 합니다" in text
    assert "<b>굵게</b> 답했고 A & B입니다" in text and "논문 & <제목>" in text
    assert "Removing both features drops F1 to 59.4." in text      # 그림이 없으면 인용문 글자로 넣습니다
    assert "심문 기록" in text and "판정: 모순" in text


def test_figure_is_placed_instead_of_the_quote():
    png = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 60), 0)
    png.clear_with(200)
    pdf = make_pdf("T", _history("답변"), lambda e, tone: png.tobytes("png"))
    doc = pymupdf.open("pdf", pdf)
    assert sum(len(page.get_images()) for page in doc) == 1
    assert _text(pdf).count("Removing both features") == 1     # 심문 기록에만 남습니다


def test_pdf_route_waits_until_the_interview_ends(client):  # noqa: F811
    _, c = client(["일치"])
    s = c.post("/sessions", json={}).json()
    assert c.get(f"/sessions/{s['id']}/report.pdf").status_code == 409
    for text in ("<b>첫</b> 답변 & 확인", "둘째 답변"):
        answer(c, s["id"], text)
    response = c.get(f"/sessions/{s['id']}/report.pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert "<b>첫</b> 답변 & 확인" in " ".join(_text(response.content).split())


def test_every_evidence_gets_a_figure_once():
    history = _history("답변")
    turn = history[0]["turns"][0]
    other = {**turn["findings"][0]["evidence"], "page": 47, "quote": "Another sentence on page 47."}
    turn["findings"] += [{**turn["findings"][0]}, {"claim": "주장2", "relation": "일치", "reason": "", "evidence": other}]
    pages = []

    def figure(evidence, tone):
        pages.append((evidence["page"], tone))
        # 같은 그림은 저장할 때 하나로 합쳐지므로 쪽마다 다른 그림을 줍니다
        png = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, evidence["page"]), 0)
        png.clear_with(200)
        return png.tobytes("png")

    doc = pymupdf.open("pdf", make_pdf("T", history, figure))
    assert pages == [(46, "bad"), (47, "good")]       # 같은 쪽 같은 문장은 한 번만
    assert sum(len(page.get_images()) for page in doc) == 2


def test_reason_in_the_record_and_correction_has_no_source_number():
    history = _history("답변")
    history[0]["turns"][0]["findings"][0]["reason"] = "근거 [1]과 [2]는 59.4라고 합니다."
    history[0]["guide"] = {"tips": ["팁"], "frame": [], "sentences": [], "correction": {
        "reason": "근거 [1]에서 59.4라고 합니다.", "quote": "q", "location": "내 논문 46쪽"}}
    text = " ".join(_text(make_pdf("T", history, lambda e, tone: None)).split())
    assert "근거는 59.4라고 합니다." in text and "근거에서 59.4라고 합니다. (내 논문 46쪽)" in text
    assert "[1]" not in text and "[2]" not in text


def test_reason_with_a_wrong_value_is_left_out_of_the_record():
    history = _history("답변")
    finding = history[0]["turns"][0]["findings"][0]
    finding["reason"] = "근거는 F1이 61.2라고 합니다."
    text = " ".join(_text(make_pdf("T", history, lambda e, tone: None)).split())
    assert "61.2" not in text and "Removing both features drops F1 to 59.4." in text
    finding["reason"] = "근거는 F1이 59.4라고 합니다."
    assert "근거는 F1이 59.4라고 합니다." in " ".join(_text(make_pdf("T", history, lambda e, tone: None)).split())
