"""정답 쪽을 아는 질문으로 검색 품질을 잽니다 (Hit@1, Hit@k, nDCG@k). 정답 쪽에 있는 글이면 찾은 것으로 봅니다.

심문할 때와 똑같이 영어 검색어로 찾습니다.
실행: uv run python -m defense.eval_search            (벡터 / 하이브리드 / 하이브리드+리랭커 비교)
      uv run python -m defense.eval_search --detail   (질문마다 찾은 쪽 보기)
"""
import argparse
import json
import math
import time

from .config import PROJECT_DIR, require_api_key
from .models import get_vector_store
from .retrieval import cite, search

METHODS = [
    ("벡터 검색", {"use_bm25": False, "use_rerank": False}),
    ("하이브리드", {"use_bm25": True, "use_rerank": False}),
    ("하이브리드+리랭커", {"use_bm25": True, "use_rerank": True}),
]


def ndcg(found: list[bool], total_relevant: int) -> float:
    """정답 쪽의 청크를 앞에 놓을수록 1에 가깝습니다."""
    best = sum(1 / math.log2(i + 2) for i in range(min(total_relevant, len(found))))
    return sum(1 / math.log2(i + 2) for i, hit in enumerate(found) if hit) / best if best else 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()
    require_api_key()

    items = json.loads((PROJECT_DIR / "data" / "search_questions.json").read_text(encoding="utf-8"))
    metadatas = get_vector_store().get(include=["metadatas"])["metadatas"]
    if not metadatas:
        raise SystemExit("색인이 비어 있습니다. 먼저 uv run python -m defense.build_index 를 실행하세요.")
    for name, options in METHODS:
        hit_1 = hit_k = 0
        total_ndcg = seconds = 0.0
        for item in items:
            def relevant(m: dict) -> bool:
                return m["paper_id"] == item["paper_id"] and m["page"] in item["pages"]

            start = time.perf_counter()
            docs = [d for d, _ in search(item["query"], args.k, **options)]
            seconds += time.perf_counter() - start
            found = [relevant(d.metadata) for d in docs]
            hit_1 += bool(found and found[0])
            hit_k += any(found)
            total_ndcg += ndcg(found + [False] * (args.k - len(found)), sum(map(relevant, metadatas)))
            if args.detail:
                print(f"  {'O' if any(found) else 'X'} {item['question']}")
                print(f"      정답 {item['pages']}쪽, 찾은 1위: {cite(docs[0]) if docs else '없음'}")
        n = len(items)
        print(f"{name}: Hit@1 {hit_1}/{n}, Hit@{args.k} {hit_k}/{n}, "
              f"쪽 기준 nDCG@{args.k} {total_ndcg / n:.2f}, 평균 {seconds / n:.1f}초")


if __name__ == "__main__":
    main()
