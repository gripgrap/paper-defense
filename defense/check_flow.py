"""15개 평가에 없는 흐름 세 가지를 실제 모델로 한 번씩 확인합니다.

1. 추궁을 받고 답변을 고치면 일치로 바뀌는가
2. 앞에서 확인된 답변과 다른 말을 하면 모순으로 보는가
3. 참고문헌과만 다르면 모순이라고 하지 않는가

실행: uv run python -m defense.check_flow
"""
from langgraph.types import Command

from .config import require_api_key
from .graph import build_graph, run_config
from .judge import CONTRADICTION, REFERENCE_DIFFERS, SUPPORTED
from .report import describe_turn

# 3번은 졸업 논문에 없고 CNN/Daily Mail 분석(2016) 5쪽에만 있는 내용입니다: CNN은 한 번 도는 데 약 3시간
STEPS = [
    {"topic": "답변 고치기", "question": "단어 일치 표시와 정렬 임베딩을 둘 다 빼면 성능은 어떻게 됩니까?",
     "answers": ["둘 다 빼도 성능은 거의 그대로입니다.", "둘 다 빼면 F1이 59.4로 크게 떨어집니다."],
     "expected": [CONTRADICTION, SUPPORTED]},
    {"topic": "앞선 답변과 다른 말", "question": "두 특징이 이 모델에 꼭 필요하다고 보십니까?",
     "answers": ["아닙니다. 두 특징을 모두 빼도 F1은 78점대로 유지됩니다."], "expected": [CONTRADICTION]},
    {"topic": "참고문헌과 다름", "question": "CNN 데이터로 학습할 때 전체 데이터를 한 번 도는 데 얼마나 걸렸습니까?",
     "answers": ["GPU 한 대로 한 번 도는 데 약 12시간이 걸렸습니다."], "expected": [REFERENCE_DIFFERS]},
]


def run(app, config: dict) -> list[list[dict]]:
    """질문마다 준비한 답변을 차례로 보냅니다. 준비한 답변보다 더 물으면 마지막 답변을 다시 보냅니다."""
    points = [{"kind": "확인", "topic": s["topic"], "question": s["question"], "basis": None} for s in STEPS]
    state = app.invoke({"weak_points": points}, config)
    while state["current"] < len(STEPS):
        answers = STEPS[state["current"]]["answers"]
        state = app.invoke(Command(resume=answers[min(len(state["turns"]), len(answers) - 1)]), config)
    return [item["turns"] for item in state["history"]]


def main() -> None:
    require_api_key()
    failed = 0
    for step, turns in zip(STEPS, run(build_graph(), run_config("check-flow"))):
        found = [t["verdict"] for t in turns][:len(step["expected"])]
        failed += found != step["expected"]
        print(f"{'O' if found == step['expected'] else 'X'} {step['topic']}: "
              f"기대 {' → '.join(step['expected'])}, 결과 {' → '.join(found)}")
        for turn in turns[:len(step["expected"])]:
            print("    답변:", turn["answer"])
            print("\n".join("    " + line for line in describe_turn(turn)))
    print(f"\n{len(STEPS)}개 중 {len(STEPS) - failed}개가 기대한 대로 나왔습니다.")


if __name__ == "__main__":
    main()
