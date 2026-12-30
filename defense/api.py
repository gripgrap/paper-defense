"""화면과 LangGraph를 잇는 FastAPI.

실행: uv run uvicorn defense.api:app
화면: http://127.0.0.1:8000
"""
import threading
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

import requests
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from openai import OpenAIError
from pydantic import BaseModel, Field

from .config import settings
from .evidence import location, shown_reason
from .graph import BLANK_CLOSING, build_graph, restart_question, run_config
from .guide import Prefetch, add_guides
from .judge import CONTRADICTION, MAX_CLAIMS, NO_EVIDENCE, REFERENCE_DIFFERS, SUPPORTED
from .library import MAX_FILE_BYTES, MAX_REFERENCES, MIN_REFERENCES, Library, UploadError
from .llm import LLMFormatError
from .page_image import render, render_around
from .papers import Paper, current_papers
from .report import FIRST_TRY, make_report, needs_work, report_items
from .report_pdf import make_pdf

prefetch = Prefetch()      # 답변에 쓸 논문 문장을 심문 중에 뒤에서 미리 고릅니다


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    prefetch.close()        # 서버를 끌 때 기다리는 일은 버립니다


app = FastAPI(title="논문 디펜스 심문관", lifespan=lifespan)
graph = build_graph()
library = Library()
_locks: dict[str, threading.Lock] = {}      # 심문마다 하나. 답변이 겹쳐 들어오는 것을 막습니다
_papers: dict[str, list[Paper]] = {}        # 심문을 시작할 때의 논문 목록

HEADS = {CONTRADICTION: "논문과 어긋납니다", REFERENCE_DIFFERS: "참고문헌과 다릅니다",
         SUPPORTED: "논문과 일치합니다", NO_EVIDENCE: "근거를 찾지 못했습니다"}
CLOSINGS = {SUPPORTED: "논문과 맞는 답변입니다.",
            CONTRADICTION: "두 번 다시 물었지만 아직 논문과 다릅니다. 보고서에 남기겠습니다.",
            REFERENCE_DIFFERS: "참고문헌과 다른 점은 보고서에 남기겠습니다.",
            NO_EVIDENCE: "제출한 문서에서는 확인되지 않습니다. 근거를 준비해 두십시오."}


class SessionRequest(BaseModel):
    retry_from: str | None = None       # 이 심문에서 틀린 질문만 다시 묻습니다


class AnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)
    # 화면이 보고 있는 질문 번호와 그 질문에서 이미 한 답변 수. 같은 답변이 두 번 들어오는 것을 알아냅니다
    number: int | None = None
    turns: int | None = None


class RestartRequest(BaseModel):
    number: int


@contextmanager
def model_errors():
    try:
        yield
    except (OpenAIError, requests.RequestException, LLMFormatError) as e:
        raise HTTPException(502, "모델 서버에서 답을 받지 못했습니다. 잠시 뒤에 다시 시도해 주세요. "
                                 f"({type(e).__name__}: {str(e)[:200]})") from e


@contextmanager
def session(session_id: str):
    lock = _locks.get(session_id)
    if lock is None:
        raise HTTPException(404, "심문을 찾을 수 없습니다. 서버를 다시 켜면 기록이 지워지므로 새로 시작해 주세요.")
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "앞에서 보낸 답변을 확인하는 중입니다.")
    try:
        yield run_config(session_id)
    finally:
        lock.release()


def _require_same_papers(session_id: str) -> None:
    if library.indexing or current_papers() != _papers[session_id]:
        raise HTTPException(409, "심문을 시작한 뒤에 논문이 바뀌었습니다. 준비 화면에서 새로 시작해 주세요.")


def turn_view(turn: dict) -> dict:
    head = "답변에서 확인할 내용을 찾지 못했습니다" if turn.get("no_claim") else HEADS[turn["verdict"]]
    against = [f["evidence"]["role"] for f in turn["findings"] if f["relation"] == "어긋남"]
    if turn["verdict"] == CONTRADICTION and "main" not in against:
        head = "앞선 답변과 어긋납니다"
    if turn["verdict"] == SUPPORTED and turn["partial"]:
        head = "확인한 내용은 논문과 일치합니다"
    if turn.get("vague"):
        head = "질문에 구체적으로 답하지 않았습니다"
    # 판정을 이끈 근거를 먼저 보여 줍니다
    order = {"어긋남": 0, "없음": 1, "일치": 2}
    findings = [{"claim": f["claim"], "relation": f["relation"], "reason": shown_reason(f),
                 "location": location(f["evidence"]) if f["evidence"] else "",
                 "quote": f["evidence"]["quote"] if f["evidence"] else "",
                 "paper_id": f["evidence"].get("paper_id", "") if f["evidence"] else "",
                 "page": f["evidence"]["page"] if f["evidence"] else None}
                for f in sorted(turn["findings"], key=lambda f: order[f["relation"]])]
    return {"prompt": turn["prompt"], "answer": turn["answer"], "verdict": turn["verdict"], "head": head,
            "note": turn["note"], "trace": turn["trace"], "findings": findings, "no_claim": bool(turn.get("no_claim")),
            "vague": bool(turn.get("vague"))}


def closing(turn: dict) -> str:
    if turn.get("no_claim") or turn.get("vague"):
        return BLANK_CLOSING
    if turn["verdict"] == SUPPORTED and turn["partial"]:
        return f"중요한 {MAX_CLAIMS}가지는 논문과 맞습니다. 나머지 내용은 확인하지 않았습니다."
    return CLOSINGS[turn["verdict"]]


def question_view(state: dict, number: int, turns: list[dict], finished: bool) -> dict:
    total = len(state["weak_points"])
    return {"number": number, "total": total, "question": state["weak_points"][number - 1]["question"],
            "prompt": None if finished else state["prompt"], "finished": finished,
            "closing": closing(turns[-1]) if finished else "",
            "last": number == total, "turns": [turn_view(t) for t in turns]}


def current_view(state: dict) -> dict:
    if state["current"] >= len(state["weak_points"]):
        return question_view(state, state["current"], state["history"][-1]["turns"], finished=True)
    return question_view(state, state["current"] + 1, state["turns"], finished=False)


@app.get("/papers")
def get_papers() -> dict:
    return library.status()


@app.post("/papers", status_code=202)
def post_papers(main: UploadFile | None = File(None), references: list[UploadFile] = File([])) -> dict:
    _require_key()
    if main is None and not references:
        raise HTTPException(400, "PDF를 골라 주세요.")
    if references and not MIN_REFERENCES <= len(references) <= MAX_REFERENCES:
        raise HTTPException(400, f"참고문헌은 {MIN_REFERENCES}편부터 {MAX_REFERENCES}편까지 한 번에 골라 주세요.")

    def read(file: UploadFile) -> tuple[str, bytes]:
        return file.filename or "", file.file.read(MAX_FILE_BYTES + 1)

    try:
        library.replace(read(main) if main else None, [read(f) for f in references])
    except UploadError as e:
        raise HTTPException(400, str(e)) from e
    return library.status()


def _pdf(paper: Paper) -> tuple[str, float]:
    """경로는 사용자가 보낸 값이 아니라 저장된 논문 목록에서 만듭니다."""
    path = settings.papers_dir / paper.filename
    if not path.is_file():
        raise HTTPException(404, "논문 파일을 찾을 수 없습니다.")
    return str(path), path.stat().st_mtime


@app.get("/papers/cover")
def get_cover() -> Response:
    """시작 화면에 보여 줄 주 논문의 첫 쪽입니다."""
    if library.indexing:
        raise HTTPException(409, "논문을 읽는 중입니다.")
    main = next((p for p in current_papers() if p.role == "main"), None)
    if main is None:
        raise HTTPException(404, "올라 있는 논문이 없습니다.")
    path, mtime = _pdf(main)
    image, *_ = render(path, 0, "", "bad", True, mtime)
    return Response(image, media_type="image/png")


def _require_key() -> None:
    if settings.api_key in ("", "your-api-key"):
        raise HTTPException(503, "API 키가 없습니다. .env 파일에 RNGD_API_KEY를 넣고 서버를 다시 켜 주세요.")


@app.post("/sessions", status_code=201)
def post_session(request: SessionRequest) -> dict:
    _require_key()
    start = {}
    if request.retry_from:
        with session(request.retry_from) as config:
            _require_same_papers(request.retry_from)
            history = _finished_history(config)
        wrong = sorted(i["number"] for i in report_items(history) if needs_work(i))
        if not wrong:
            raise HTTPException(400, "다시 연습할 질문이 없습니다.")
        start["weak_points"] = [{k: history[n - 1][k] for k in ("kind", "topic", "question", "basis")} for n in wrong]
    if library.status()["state"] != "ready":
        raise HTTPException(409, "아직 논문을 읽지 못했습니다. 준비 화면을 확인해 주세요.")
    session_id, papers = uuid.uuid4().hex, current_papers()
    prefetch.drop_waiting(keep=request.retry_from or "")
    with model_errors():
        state = graph.invoke(start, run_config(session_id))
    _papers[session_id], _locks[session_id] = papers, threading.Lock()
    return {"id": session_id, **current_view(state)}


@app.get("/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    with session(session_id) as config:
        return current_view(graph.get_state(config).values)


def _start_guide(session_id: str, state: dict, number: int, background: BackgroundTasks) -> None:
    """'일치'가 아닌 판정이나 답하지 못한 답변이 처음 나오면, 판정 응답을 보낸 뒤 답변에 쓸 문장을 뒤에서 고르기 시작합니다."""
    turns = state["turns"] if state["current"] + 1 == number else state["history"][number - 1]["turns"]
    if any(t.get("no_claim") or t["verdict"] != SUPPORTED for t in turns):
        item = {**state["weak_points"][number - 1], "turns": turns}
        background.add_task(prefetch.start, session_id, number, item)


@app.post("/sessions/{session_id}/answers")
def post_answer(session_id: str, request: AnswerRequest, background: BackgroundTasks) -> dict:
    answer = request.answer.strip()
    if not answer:
        raise HTTPException(400, "답변을 적어 주세요.")
    with session(session_id) as config:
        _require_same_papers(session_id)
        snapshot = graph.get_state(config)
        number = snapshot.values["current"] + 1
        sent = (request.number, request.turns)
        if None not in sent and snapshot.next != ("write_advice",) and sent != (number, len(snapshot.values["turns"])):
            raise HTTPException(409, "이미 받은 답변입니다. 화면을 새로 고쳐 주세요.")
        if number > len(snapshot.values["weak_points"]) and "write_advice" not in snapshot.next:
            raise HTTPException(409, "이미 끝난 심문입니다.")
        with model_errors():
            if any(task.interrupts for task in snapshot.tasks):
                state = graph.invoke(Command(resume=answer), config)
            else:
                # 앞에서 모델 호출이 실패해 중간에 멈춘 경우입니다
                if snapshot.next != ("write_advice",):
                    graph.update_state(config, {"answer": answer, "retries": 0, "findings": [], "verdict": "",
                                                "note": "", "rechecked": False}, as_node="ask")
                else:
                    number -= 1
                state = graph.invoke(None, config)
        _start_guide(session_id, state, number, background)
        if state["current"] + 1 == number:      # 같은 질문을 다시 묻는 중
            return current_view(state)
        return question_view(state, number, state["history"][number - 1]["turns"], finished=True)


@app.post("/sessions/{session_id}/restart")
def post_restart(session_id: str, request: RestartRequest) -> dict:
    with session(session_id) as config:
        try:
            restart_question(graph, config, request.number)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        prefetch.forget(session_id, request.number)
        return current_view(graph.get_state(config).values)


@app.get("/sessions/{session_id}/page-image")
def get_page_image(session_id: str, paper_id: str, page: int = Query(ge=1), quote: str = Query("", max_length=4000),
                   tone: Literal["bad", "good"] = "bad") -> Response:
    # 그림 여러 장을 함께 부르므로 답변용 잠금은 쓰지 않습니다
    if session_id not in _papers:
        raise HTTPException(404, "심문을 찾을 수 없습니다. 서버를 다시 켜면 기록이 지워지므로 새로 시작해 주세요.")
    paper = next((p for p in _papers[session_id] if p.id == paper_id), None)
    if paper is None:
        raise HTTPException(404, "이 심문에 올라 있지 않은 논문입니다.")
    _require_same_papers(session_id)        # 색인이 PDF를 다시 쓰는 중에는 열지 않습니다
    path, mtime = _pdf(paper)
    try:
        image, found, top = render(path, page + paper.page_offset - 1, quote, tone, False, mtime)
    except IndexError as e:
        raise HTTPException(404, "논문에 없는 쪽입니다.") from e
    return Response(image, media_type="image/png",
                    headers={"X-Quote-Found": "true" if found else "false", "X-Quote-Top": f"{top:.4f}"})


def _finished_history(config: dict) -> list[dict]:
    state = graph.get_state(config).values
    if state["current"] < len(state["weak_points"]):
        raise HTTPException(409, "아직 심문이 끝나지 않았습니다.")
    return state["history"]


def _history_with_guides(config: dict) -> list[dict]:
    """보고서를 처음 열 때 답변 틀과 답변에 쓸 논문 문장을 마무리해 심문 기록에 저장합니다. 다음부터는 다시 부르지 않습니다.
    심문 중에 뒤에서 고른 문장이 있으면 그것을 쓰고, 만드는 중이면 그것만 기다립니다."""
    history = _finished_history(config)
    with model_errors():
        guided = add_guides(history, prefetch.take(config["configurable"]["thread_id"]))
    if guided is not history:
        graph.update_state(config, {"history": guided}, as_node="write_advice")
    return guided


@app.get("/sessions/{session_id}/report")
def get_report(session_id: str) -> dict:
    with session(session_id) as config:
        history = _history_with_guides(config)
    items = report_items(history)
    return {"paper": next(p.title for p in _papers[session_id] if p.role == "main"),
            "total": len(items), "needs_work": sum(map(needs_work, items)),
            "to_fix": [i for i in items if i["tag"] != FIRST_TRY],
            "correct": [i for i in items if i["tag"] == FIRST_TRY],
            "markdown": make_report(history)}


@app.get("/sessions/{session_id}/report.pdf")
def get_report_pdf(session_id: str) -> Response:
    with session(session_id) as config:
        history = _history_with_guides(config)
    _require_same_papers(session_id)        # 근거 그림을 심문할 때와 같은 PDF에서 잘라야 합니다
    papers = {p.id: p for p in _papers[session_id]}

    def figure(evidence: dict, tone: str) -> bytes | None:
        # 그림을 못 만들면 보고서는 인용문 글자로 대신합니다
        paper = papers.get(evidence["paper_id"])
        if paper is None or not evidence["page"]:
            return None
        try:
            path, mtime = _pdf(paper)
            return render_around(path, evidence["page"] + paper.page_offset - 1, evidence["quote"], tone, mtime)
        except (HTTPException, IndexError):
            return None

    pdf = make_pdf(next(p.title for p in _papers[session_id] if p.role == "main"), history, figure)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": "attachment; filename=\"report.pdf\"; "
                                                    "filename*=UTF-8''%EC%A7%84%EB%8B%A8%EB%B3%B4%EA%B3%A0%EC%84%9C.pdf"})


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
