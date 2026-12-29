"""가짜 모델로 화면이 쓰는 주소를 확인합니다."""
import pymupdf
import pytest
from fastapi.testclient import TestClient
from test_graph import Fake

from defense import api, library
from defense.ingest import find_page_offset


@pytest.fixture
def client(monkeypatch):
    def make(relations, **options):
        fake = Fake(monkeypatch, relations, **options)
        monkeypatch.setattr(api, "graph", fake.graph)
        monkeypatch.setattr(api, "_require_key", lambda: None)
        monkeypatch.setattr(api.library, "status", lambda: {"state": "ready", "papers": [{"role": "main", "title": "T"}]})
        return fake, TestClient(api.app)
    return make


def answer(c, session_id, text="답변"):
    return c.post(f"/sessions/{session_id}/answers", json={"answer": text})


def test_whole_interview_and_retry_of_wrong_questions(client):
    _, c = client(["어긋남", "일치", "없음"])
    s = c.post("/sessions", json={}).json()
    assert (s["number"], s["total"], s["finished"], s["turns"]) == (1, 2, False, [])
    assert c.get(f"/sessions/{s['id']}/report").status_code == 409
    a = answer(c, s["id"]).json()
    assert not a["finished"] and a["turns"][0]["head"] == "논문과 어긋납니다"
    assert a["turns"][0]["findings"][0]["location"] == "내 논문 47쪽"
    assert a["turns"][0]["trace"][-1] == "두 번째 모델이 같은 근거로 다시 확인"
    assert answer(c, s["id"]).json()["finished"]
    assert c.get(f"/sessions/{s['id']}").json()["number"] == 2
    last = answer(c, s["id"]).json()
    assert last["finished"] and last["last"]
    assert answer(c, s["id"]).status_code == 409
    report = c.get(f"/sessions/{s['id']}/report").json()
    assert [i["tag"] for i in report["to_fix"]] == ["근거 없음", "고쳐서 일치"] and report["needs_work"] == 1
    again = c.post("/sessions", json={"retry_from": s["id"]}).json()
    assert again["total"] == 1 and again["question"] == "질문2"


def test_blank_answer_view_has_no_evidence_hint(client):
    _, c = client(["일치"], claims=0)
    s = c.post("/sessions", json={}).json()
    first = answer(c, s["id"], "모르겠어").json()
    turn = first["turns"][0]
    assert not first["finished"] and first["prompt"] == "질문1" and turn["no_claim"]
    assert turn["head"] == "답변에서 확인할 내용을 찾지 못했습니다"
    assert turn["note"] == "논문의 내용이나 결과를 넣어 한 문장으로 답해 주세요."
    second = answer(c, s["id"], "ㅁㄴㅇㄹ").json()
    assert second["finished"] and second["closing"] == "다음 질문으로 넘어갑니다. 이 질문은 보고서에 남기겠습니다."
    assert all("근거를 찾지 못했습니다" not in t["head"] and "쪽" not in t["note"] for t in second["turns"])


@pytest.mark.parametrize("failing", ["주장 추출", "근거 확인", "판정", "모순 재확인", "답변 제안"])
def test_answer_can_be_sent_again_after_a_model_error(client, monkeypatch, failing):
    from defense import judge
    from defense.llm import LLMFormatError
    fake, c = client(["어긋남"])
    working, broken = judge.call_json, [True]

    def call(step, *args, **values):
        if step == failing and broken[0]:
            raise ConnectionErrorLike()
        return working(step, *args, **values)

    import requests
    class ConnectionErrorLike(requests.ConnectionError):
        pass

    monkeypatch.setattr(judge, "call_json", call)
    s = c.post("/sessions", json={}).json()
    results = []
    for _ in range(12):
        r = answer(c, s["id"])
        if r.status_code == 502:
            broken[0] = False
            continue
        results.append(r.json())
        if results[-1]["finished"] and results[-1]["last"]:
            break
    assert not broken[0] and len(results) == 6
    assert c.get(f"/sessions/{s['id']}/report").json()["needs_work"] == 2


def test_restart_and_bad_requests(client):
    _, c = client(["일치"])
    s = c.post("/sessions", json={}).json()
    answer(c, s["id"])
    assert c.post(f"/sessions/{s['id']}/restart", json={"number": 1}).json()["number"] == 1
    assert c.post(f"/sessions/{s['id']}/restart", json={"number": 2}).status_code == 409
    assert answer(c, s["id"], "   ").status_code == 400
    assert answer(c, "nope").status_code == 404
    assert c.post("/papers").status_code == 400
    assert c.post("/papers", files={"main": ("a.pdf", b"not a pdf")}).status_code == 400


def test_same_answer_sent_twice_is_rejected(client):
    _, c = client(["어긋남"])
    s = c.post("/sessions", json={}).json()
    body = {"answer": "답변", "number": 1, "turns": 0}
    assert c.post(f"/sessions/{s['id']}/answers", json=body).status_code == 200
    assert c.post(f"/sessions/{s['id']}/answers", json=body).status_code == 409
    assert c.post(f"/sessions/{s['id']}/answers", json={**body, "turns": 1}).status_code == 200


def test_partly_checked_answer_is_not_called_fully_correct(client):
    _, c = client(["일치"], claims=4)
    s = c.post("/sessions", json={}).json()
    a = answer(c, s["id"]).json()
    assert a["turns"][0]["head"] == "확인한 내용은 논문과 일치합니다" and "확인하지 않았습니다" in a["closing"]
    answer(c, s["id"])
    report = c.get(f"/sessions/{s['id']}/report").json()
    assert all(i["partial"] for i in report["correct"]) and "직접 확인하세요" in report["markdown"]


def test_interview_stops_when_the_papers_change(client, monkeypatch):
    _, c = client(["일치"])
    s = c.post("/sessions", json={}).json()
    monkeypatch.setattr(api, "current_papers", lambda: [])
    assert answer(c, s["id"]).status_code == 409


def test_failed_embedding_keeps_the_old_index(monkeypatch):
    from langchain_core.documents import Document
    from defense import build_index

    class Store:
        ids, broken = {"old-1", "same"}, True

        def get(self, **_):
            return {"ids": list(self.ids)}

        def add_documents(self, chunks, ids):
            if self.broken:
                self.ids = self.ids | {"new"}       # 일부만 들어간 뒤에 멈춘 경우
                raise ConnectionError
            self.ids = self.ids | set(ids)

        def delete(self, ids):
            self.ids = self.ids - set(ids)

    store = Store()
    monkeypatch.setattr(build_index, "get_vector_store", lambda: store)
    chunks = [Document("x", metadata={"chunk_id": i}) for i in ("same", "new")]
    with pytest.raises(ConnectionError):
        build_index.save_chunks(chunks)
    assert store.ids == {"old-1", "same"}
    store.broken = False
    build_index.save_chunks(chunks)
    assert store.ids == {"same", "new"}


def test_one_reference_is_not_enough(client):
    _, c = client(["일치"])
    assert c.post("/papers", files=[("references", ("a.pdf", b"x"))]).status_code == 400


def test_screens_are_served(client):
    _, c = client(["일치"])
    assert all(c.get(path).status_code == 200 for path in ("/", "/interview.html", "/report.html", "/style.css"))


def test_failed_upload_keeps_the_old_papers(monkeypatch, tmp_path):
    from dataclasses import replace
    settings = replace(library.settings, papers_dir=tmp_path, library_path=tmp_path / "library.json")
    monkeypatch.setattr(library, "settings", settings)
    monkeypatch.setattr("defense.papers.settings", settings)
    monkeypatch.setattr(library, "load_all", lambda: ([], []))
    monkeypatch.setattr(library, "save_chunks", lambda chunks: pytest.fail("빈 색인을 저장하면 안 됩니다"))
    started = []
    monkeypatch.setattr(library.threading, "Thread", lambda target, args, daemon: started.append((target, args)) or
                        type("T", (), {"start": lambda self: None})())
    before = library.current_papers()
    lib = library.Library()
    pdf = pymupdf.open()
    pdf.new_page()
    lib.replace(("../../x.pdf", pdf.tobytes()), [])
    assert lib.indexing and [p.name[:3] for p in tmp_path.glob("*.pdf")] == ["up-"]
    with pytest.raises(library.UploadError):
        lib.replace(("y.pdf", pdf.tobytes()), [])
    target, args = started[0]
    target(*args)
    assert not lib.indexing and "글자를 읽을 수 없는" in lib.error and library.current_papers() == before


def test_printed_page_numbers_are_found(tmp_path):
    pdf = pymupdf.open()
    for i in range(10):
        page = pdf.new_page()
        page.insert_text((72, 72), "Some body text")
        if i >= 4:
            page.insert_text((300, 800), str(i - 3))
    pdf.save(tmp_path / "a.pdf")
    assert find_page_offset(tmp_path / "a.pdf") == 4


def test_page_image_only_for_papers_in_the_session(client, monkeypatch, tmp_path):
    from dataclasses import replace
    from defense.papers import Paper
    pdf = pymupdf.open()
    for text in ("cover", "Table 3.5 No aligned 59.4 (-19.4)"):
        pdf.new_page().insert_text((72, 200), text)
    pdf.save(tmp_path / "p1.pdf")
    papers = [Paper("p1", "T", "T", "main", page_offset=1)]
    monkeypatch.setattr(api, "settings", replace(api.settings, papers_dir=tmp_path))
    monkeypatch.setattr(api, "current_papers", lambda: papers)
    _, c = client(["일치"])
    s = c.post("/sessions", json={}).json()
    monkeypatch.setitem(api._papers, s["id"], papers)
    url = f"/sessions/{s['id']}/page-image"

    ok = c.get(url, params={"paper_id": "p1", "page": 1, "quote": "No aligned 59.4 (-19.4)", "tone": "good"})
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.headers["X-Quote-Found"] == "true"
    missing = c.get(url, params={"paper_id": "p1", "page": 1, "quote": "논문에 없는 문장"})
    assert missing.status_code == 200 and missing.headers["X-Quote-Found"] == "false"
    assert 0 < float(ok.headers["X-Quote-Top"]) < 1 and float(missing.headers["X-Quote-Top"]) == 0
    assert c.get(url, params={"paper_id": "../p1", "page": 1}).status_code == 404
    assert c.get(url, params={"paper_id": "p1", "page": 2}).status_code == 404
    assert c.get(url, params={"paper_id": "p1", "page": 0}).status_code == 422
    assert c.get(url, params={"paper_id": "p1", "page": 1, "tone": "red"}).status_code == 422
    assert c.get(f"/sessions/none/page-image", params={"paper_id": "p1", "page": 1}).status_code == 404
    assert c.get("/papers/cover").headers["content-type"] == "image/png"
