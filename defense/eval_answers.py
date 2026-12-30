"""평가용 답변 15개로 판정 정확도와 시간을 잽니다. 결과는 logs 폴더에 CSV로 남습니다.

실행: uv run python -m defense.eval_answers               (우리 방식)
      uv run python -m defense.eval_answers --limit 1     (문제 하나만 먼저 돌려 보기)
      uv run python -m defense.eval_answers --fast        (단순한 단계만 짧게 생각하기)
      uv run python -m defense.eval_answers --same-docs   (비교군과 같은 문서 3편에서만 찾기)
      uv run python -m defense.eval_answers --baseline    (비교군: 논문을 통째로 넣은 LLM 한 번)
"""
import argparse
import csv
import json
import re
import time
from datetime import datetime
from typing import Literal

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command
from pydantic import BaseModel

from . import graph, judge, llm
from .config import PROJECT_DIR, require_api_key, settings
from .evidence import find_quote
from .graph import build_graph, run_config
from .ingest import load_all
from .llm import LOG_PATH, call_json
from .models import check_served_model, get_vector_store

ITEMS_PATH = PROJECT_DIR / "data" / "eval_answers.json"
LOGS_DIR = PROJECT_DIR / "logs"
TARGET_SECONDS = 10
DETAIL_FIELDS = ["id", "expected", "verdict", "correct", "answer_pages", "found_pages", "quotes", "quotes_on_page",
                 "page_matches", "correct_with_page", "seconds", "calls", "quote", "reason", "error"]


def ask_ours(item: dict) -> dict:
    """심문할 때와 같은 흐름으로 답변 하나를 판정합니다. 재질문과 답변 제안 전에 멈춥니다."""
    app, config = build_graph(), run_config(f"eval-{item['id']}")
    app.invoke({"weak_points": [{"kind": "평가", "topic": item["topic"], "question": item["question"],
                                   "basis": None}]}, config)
    for update in app.stream(Command(resume=item["answer"]), config, stream_mode="updates"):
        if "record" in update:
            turn = update["record"]["turns"][-1]
            break
    # 질문에 답하지 않은 경우를 논문에서 근거를 찾지 못한 정답으로 세지 않는다.
    if turn.get("no_claim") or turn.get("vague"):
        return {"verdict": "모호" if turn.get("vague") else "무응답", "reason": turn["note"], "evidence": []}
    # 판정을 정한 근거를 모두 봅니다
    relation = {judge.SUPPORTED: "일치", judge.NO_EVIDENCE: ""}.get(turn["verdict"], "어긋남")
    findings = [f for f in turn["findings"] if f["relation"] == relation]
    return {"verdict": turn["verdict"], "reason": " / ".join(f["reason"] for f in findings) or turn["note"],
            "evidence": [{"source": f["evidence"]["title"], "page": f["evidence"].get("page"),
                          "quote": f["evidence"]["quote"]} for f in findings]}


class WholePaperAnswer(BaseModel):
    verdict: Literal["모순", "참고문헌과 다름", "일치", "근거 없음"]
    source: str | None = ""
    page: int | None = None
    quote: str | None = ""
    reason: str | None = ""


whole_paper_prompt = ChatPromptTemplate.from_messages([
    ("system", """졸업 논문 심사에서 나온 답변을 아래 논문과 대조해 판정하세요. 논문에 있는 내용만 쓰고, 아는 지식은 쓰지 마세요.
- 모순: 답변이 내 논문과 동시에 참일 수 없습니다.
- 참고문헌과 다름: 내 논문과는 어긋나지 않지만 참고문헌과 어긋납니다.
- 일치: 답변의 모든 주장을 논문이 직접 뒷받침합니다.
- 근거 없음: 답변을 뒷받침하거나 반박하는 문장이 없습니다.
- quote에는 근거 문장을 한 글자도 바꾸지 말고 옮기고, source와 page에는 그 글 앞에 적힌 논문 이름과 쪽 번호를 쓰세요.
- 이 JSON만 출력하세요: {{"verdict": "모순|참고문헌과 다름|일치|근거 없음", "source": "논문 이름", "page": 쪽 번호, "quote": "원문", "reason": "이유"}}"""),
    ("human", "{papers}\n\n[질문]\n{question}\n\n[답변]\n{answer}"),
])


def ask_whole_paper(item: dict, pages: list[Document]) -> dict:
    """비교군: 주 논문과 핵심 참고문헌 2편을 통째로 넣고 한 번에 묻습니다."""
    kinds = {"main": "내 논문", "core": "참고문헌"}
    papers = "\n\n".join(f"[{kinds[p.metadata['role']]} {p.metadata['title']} {p.metadata['page']}쪽]\n{p.page_content}"
                         for p in pages if p.metadata["role"] in kinds)
    result = call_json("비교군", settings.llm_model, whole_paper_prompt, WholePaperAnswer,
                       papers=papers, question=item["question"], answer=item["answer"])
    evidence = [] if result.verdict == judge.NO_EVIDENCE else [
        {"source": result.source or "", "page": result.page, "quote": result.quote or ""}]
    return {"verdict": result.verdict, "reason": result.reason, "evidence": evidence}


def on_page(evidence: dict, pages: list[Document]) -> bool:
    """제시한 논문의 그 쪽에 인용문이 정말 있는지 봅니다. 두 방식을 똑같이 확인합니다."""
    def plain(text: str) -> str:        # 표의 칸 구분은 방식마다 다르게 적으므로 빼고 비교합니다
        return " ".join(re.sub(r"[|/]", " ", text).split())

    return any(p.metadata["page"] == evidence["page"] and p.metadata["title"] in evidence["source"]
               and find_quote(plain(evidence["quote"]), plain(p.page_content)) for p in pages)


def score(item: dict, result: dict, pages: list[Document]) -> dict:
    main_title = next(p.metadata["title"] for p in pages if p.metadata["role"] == "main")
    evidence, checked = result["evidence"], [on_page(e, pages) for e in result["evidence"]]
    correct = result["verdict"] == item["expected"]
    # 정답 쪽에서, 실제로 있는 문장을 근거로 댔는지
    page_matches = any(ok and e["page"] in item["pages"] and main_title in e["source"]
                       for e, ok in zip(evidence, checked))
    return {"id": item["id"], "expected": item["expected"], "verdict": result["verdict"], "correct": correct,
            "answer_pages": item["pages"], "found_pages": [e["page"] for e in evidence],
            "quotes": len(evidence), "quotes_on_page": sum(checked), "page_matches": page_matches,
            "correct_with_page": correct and (page_matches or not item["pages"]),
            "quote": " / ".join(e["quote"] for e in evidence), "reason": result["reason"], "error": ""}


def failed(item: dict, error: Exception) -> dict:
    """모델 오류는 틀린 것으로 세지만, 무슨 오류였는지 남깁니다."""
    return {"id": item["id"], "expected": item["expected"], "verdict": "오류", "correct": False,
            "answer_pages": item["pages"], "found_pages": [], "quotes": 0, "quotes_on_page": 0, "page_matches": False,
            "correct_with_page": False, "quote": "", "reason": "", "error": f"{type(error).__name__}: {error}"[:300]}


def summarize(rows: list[dict]) -> dict:
    def correct(verdict: str) -> str:
        group = [r for r in rows if r["expected"] == verdict]
        return f"{sum(r['correct'] for r in group)}/{len(group)}"

    def accused(verdict: str) -> str:
        group = [r for r in rows if r["expected"] == verdict]
        return f"{sum(r['verdict'] == judge.CONTRADICTION for r in group)}/{len(group)}"

    times = [r["seconds"] for r in rows if not r["error"]]
    return {"모순 찾음": correct(judge.CONTRADICTION),
            "잘못된 추궁": accused(judge.SUPPORTED),       # 기획서의 정의: 일치 답변을 모순으로 판정한 수
            "근거 없음을 모순으로 봄": accused(judge.NO_EVIDENCE),
            "일치 맞힘": correct(judge.SUPPORTED),
            "근거 없음 맞힘": correct(judge.NO_EVIDENCE),
            "인용문이 그 쪽에 있음": f"{sum(r['quotes_on_page'] for r in rows)}/{sum(r['quotes'] for r in rows)}",
            "판정과 근거 쪽이 모두 맞음": f"{sum(r['correct_with_page'] for r in rows)}/{len(rows)}",
            "평균 시간(초, 오류 제외)": round(sum(times) / len(times), 1) if times else "",
            "가장 오래 걸린 시간(초)": max(r["seconds"] for r in rows),
            f"{TARGET_SECONDS}초 안에 정상 완료": f"{sum(t <= TARGET_SECONDS for t in times)}/{len(rows)}",
            "평균 호출 횟수": round(sum(r["calls"] for r in rows) / len(rows), 1),
            "오류": sum(bool(r["error"]) for r in rows)}


def count_calls() -> int:
    """logs/calls.csv에 남은 호출 수. 검색 한 번은 임베딩과 리랭커를 묶어 1로 셉니다."""
    if not LOG_PATH.exists():
        return 0
    with LOG_PATH.open(encoding="utf-8-sig") as f:
        return sum(1 for _ in f) - 1


def save(rows: list[dict], summary: dict, method: str, now: datetime) -> str:
    LOGS_DIR.mkdir(exist_ok=True)
    detail = LOGS_DIR / f"eval_{now:%m%d_%H%M%S}_{method}.csv"
    with detail.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, DETAIL_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    # 모델이나 방식을 바꿔 여러 번 잰 결과를 한 파일에 쌓아 비교합니다. 엑셀이 6/10을 날짜로 바꾸지 않게 '6 of 10'으로 씁니다
    path = LOGS_DIR / "eval_summary.csv"
    row = {"시각": f"{now:%Y-%m-%d %H:%M}", "방식": method, "모델": settings.llm_model,
           **{k: v.replace("/", " of ") if isinstance(v, str) else v for k, v in summary.items()}}
    is_new = not path.exists()
    with path.open("a", newline="", encoding="utf-8-sig" if is_new else "utf-8") as f:
        writer = csv.DictWriter(f, list(row))
        if is_new:
            writer.writeheader()
        writer.writerow(row)
    return detail.name


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", action="store_true", help="논문을 통째로 넣은 LLM을 잽니다")
    parser.add_argument("--same-docs", action="store_true", help="비교군과 같은 문서 3편에서만 찾습니다")
    parser.add_argument("--fast", action="store_true", help="주장 추출과 검색어 바꾸기를 짧게 처리합니다. RNGD_FAST_EVIDENCE=1이면 근거 확인도 포함합니다")
    parser.add_argument("--limit", type=int, help="앞에서부터 몇 문제만 풉니다")
    args = parser.parse_args()
    if args.fast and args.baseline:
        parser.error("--fast는 우리 방식에만 쓸 수 있습니다.")
    llm.fast_mode = args.fast
    require_api_key()
    check_served_model()
    if args.same_docs:
        graph.RETRY_ROLES = graph.FIRST_ROLES
    method = "baseline" if args.baseline else "ours-3papers" if args.same_docs else "ours"
    method += "-fast" if args.fast else ""

    items = json.loads(ITEMS_PATH.read_text(encoding="utf-8"))[:args.limit]
    pages, _ = load_all()
    main_page = next((p for p in pages if p.metadata["role"] == "main"), None)
    if not main_page or any(i["paper_id"] not in (None, main_page.metadata["paper_id"]) for i in items):
        raise SystemExit("이 평가는 기본 논문용입니다. data/library.json을 옮기고 build_index를 다시 실행하세요.")
    if not args.baseline and not get_vector_store().get(limit=1)["ids"]:
        raise SystemExit("색인이 비어 있습니다. 먼저 uv run python -m defense.build_index 를 실행하세요.")

    now, rows = datetime.now(), []
    for item in items:
        start, calls = time.perf_counter(), count_calls()
        try:
            result = ask_whole_paper(item, pages) if args.baseline else ask_ours(item)
            row = score(item, result, pages)
        except Exception as error:      # 한 문제가 실패해도 나머지는 계속 잽니다
            row = failed(item, error)
        row["seconds"] = round(time.perf_counter() - start, 1)
        row["calls"] = count_calls() - calls
        rows.append(row)
        print(f"{'O' if row['correct'] else 'X'} {item['id']:>2}번 {item['topic']}: "
              f"정답 {row['expected']}, 결과 {row['verdict']} ({row['seconds']}초) {row['error']}")

    summary = summarize(rows)
    print()
    for name, value in summary.items():
        print(f"{name}: {value}")
    name = save(rows, summary, method, now)
    print(f"\n저장: logs/{name}, logs/eval_summary.csv")


if __name__ == "__main__":
    main()
