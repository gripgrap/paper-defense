"""터미널에서 심문을 해 봅니다. 웹 화면을 붙이기 전에 흐름을 확인하는 용도입니다.

실행: uv run python -m defense.interview
"""
import time

from langgraph.types import Command

from .config import PROJECT_DIR, require_api_key
from .graph import build_graph, run_config
from .guide import add_guides
from .llm import LLMFormatError
from .report import describe_turn, make_report


def _invoke(graph, value, config):
    """모델 호출이 실패하면 멈춘 단계부터 다시 시도할 수 있습니다. 앞의 답변은 사라지지 않습니다."""
    while True:
        try:
            return graph.invoke(value, config)
        except Exception as e:
            if not isinstance(e, (LLMFormatError, OSError)) and "openai" not in type(e).__module__:
                raise
            print(f"\n모델 호출 실패: {e}")
            if input("다시 시도할까요? (y/n) ").strip().lower() != "y":
                raise SystemExit(1) from e
            value = None


def main() -> None:
    require_api_key()
    graph, config = build_graph(), run_config("terminal")
    print("논문을 읽고 질문 5개를 만드는 중입니다...")
    state = _invoke(graph, {}, config)
    while "__interrupt__" in state:
        ask = state["__interrupt__"][0].value
        again = f" (다시 묻기 {ask['follow_ups']}회)" if ask["follow_ups"] else ""
        print(f"\n[질문 {ask['number']}/{ask['total']}{again}] {ask['question']}")
        answer = ""
        while not answer:
            answer = input("답변> ").strip()
        start = time.perf_counter()
        state = _invoke(graph, Command(resume=answer), config)
        print(f"({time.perf_counter() - start:.1f}초)")
        turns = state["turns"] or state["history"][-1]["turns"]
        print("\n".join(describe_turn(turns[-1])))

    path = PROJECT_DIR / "logs" / "report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(make_report(add_guides(state["history"])), encoding="utf-8")
    print(f"\n심문이 끝났습니다. 진단 보고서: {path}")


if __name__ == "__main__":
    main()
