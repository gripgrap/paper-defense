"""한 문제가 어느 단계에서 틀리는지 봅니다. 주장 추출, 검색, 근거 확인을 따로 여러 번 시험합니다.

실행: uv run python -m defense.check_steps 1
"""
import argparse
import json

from langchain_core.documents import Document

from . import judge, llm
from .check_recheck import load_cases
from .config import require_api_key, settings
from .eval_answers import ITEMS_PATH
from .graph import FIRST_ROLES, _pick
from .models import check_served_model
from .retrieval import search


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", type=int, help="문제 번호")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    require_api_key()
    check_served_model()
    item = next(i for i in json.loads(ITEMS_PATH.read_text(encoding="utf-8")) if i["id"] == args.id)
    gold = next((e for i, e in load_cases() if i["id"] == args.id), None)
    print(f"{item['id']}번 {item['topic']}, 정답 {item['expected']} {item['pages']}쪽\n답변: {item['answer']}")

    for name, fast in {"기본": False, "--fast": True}.items():
        llm.fast_mode = fast
        for n in range(1, args.repeat + 1):
            print(f"\n[{name} {n}회]")
            for c in judge.extract_claims(item["question"], item["answer"])[0]:
                docs = _pick([d for d, _ in search(c["query"], k=settings.rerank_candidates, roles=FIRST_ROLES)])
                pages = [f"{d.metadata['title'][:12]} {d.metadata['page']}쪽" for d in docs]
                print(f"  주장: {c['claim']}\n  검색어: {c['query']}\n  찾은 글: {', '.join(pages)}")
                print(f"  근거 충분: {judge.has_enough_evidence(c['claim'], docs, question=item['question'])}")
                if gold:    # 검색이 맞았다고 치고 근거 확인만 봅니다
                    answer_doc = Document(page_content=gold["text"], metadata={**gold, "role": "main"})
                    print(f"  정답 글만 주었을 때 근거 충분: {judge.has_enough_evidence(c['claim'], [answer_doc], question=item['question'])}")


if __name__ == "__main__":
    main()
