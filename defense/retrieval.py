"""하이브리드 검색: 벡터 검색과 BM25 결과를 RRF로 합치고, 리랭커로 다시 정렬합니다."""
import re
from functools import lru_cache

import requests
from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

from .config import settings
from .models import get_vector_store


RRF_K = 60      # 순위를 합칠 때 쓰는 상수. 클수록 1위와 2위의 점수 차이가 작아집니다


def tokenize(text: str) -> list[str]:
    """79.0 같은 숫자와 f_aligned 같은 이름은 나누지 않습니다."""
    return re.findall(r"\d+(?:\.\d+)?|[^\W\d][\w-]*", text.lower())


@lru_cache
def _bm25_index(roles: tuple[str, ...]) -> tuple[list[Document], BM25Okapi | None]:
    """벡터 저장소에 든 것과 같은 청크로 BM25 색인을 만듭니다."""
    saved = get_vector_store().get(where={"role": {"$in": list(roles)}}, include=["documents", "metadatas"])
    docs = [Document(page_content=t, metadata=m) for t, m in zip(saved["documents"], saved["metadatas"])]
    return docs, BM25Okapi([tokenize(d.page_content) for d in docs]) if docs else None


def clear_bm25_index() -> None:
    _bm25_index.cache_clear()


_CHUNK_ORDER = re.compile(r"-p(\d+)-(\d+)$")     # chunk_id는 "논문-p인쇄쪽수-그 쪽 안의 순번"입니다


def _order(doc: Document) -> tuple[int, int]:
    match = _CHUNK_ORDER.search(doc.metadata["chunk_id"])
    return (int(match[1]), int(match[2])) if match else (0, 0)


def stored_chunk(chunk_id: str, role: str) -> Document | None:
    """색인에 저장된 조각. 근거 기록에는 없는 절 번호 같은 정보를 다시 얻을 때 씁니다."""
    docs, _ = _bm25_index((role,))
    return next((d for d in docs if d.metadata["chunk_id"] == chunk_id), None)


def previous_chunk(doc: Document) -> Document | None:
    """같은 논문에서 바로 앞 조각. 조각만 보면 무엇에 대한 설명인지 모를 때 함께 봅니다."""
    docs, _ = _bm25_index((doc.metadata["role"],))
    key = _order(doc)
    before = [d for d in docs if d.metadata.get("paper_id") == doc.metadata.get("paper_id") and _order(d) < key]
    return max(before, key=_order) if before else None


def bm25_search(query: str, k: int, roles: tuple[str, ...]) -> list[Document]:
    docs, index = _bm25_index(tuple(sorted(roles)))
    if index is None:
        return []
    scores = index.get_scores(tokenize(query))
    best = sorted(range(len(docs)), key=lambda i: scores[i], reverse=True)[:k]
    return [docs[i] for i in best if scores[i] > 0]


def vector_search(query: str, k: int, roles: tuple[str, ...]) -> list[Document]:
    return get_vector_store().similarity_search(query, k=k, filter={"role": {"$in": list(roles)}})


def merge_rankings(rankings: list[list[Document]], k: int) -> list[tuple[Document, float]]:
    """RRF: 순위의 역수를 더합니다. 같은 청크는 하나로 합쳐집니다."""
    scores: dict[str, float] = {}
    docs: dict[str, Document] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            chunk_id = doc.metadata["chunk_id"]
            docs[chunk_id] = doc
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_K + rank)
    return [(docs[i], scores[i]) for i in sorted(scores, key=scores.get, reverse=True)[:k]]


def rerank(query: str, docs: list[Document], k: int) -> list[tuple[Document, float]]:
    if not docs:
        return []
    response = requests.post(
        f"{settings.base_url}/rerank",
        headers={"Authorization": f"Bearer {settings.api_key}"},
        json={"model": settings.reranker_model, "query": query,
              "documents": [d.page_content for d in docs], "top_n": k},
        timeout=60,
    )
    response.raise_for_status()
    return [(docs[r["index"]], r["relevance_score"]) for r in response.json()["results"]]


def search(query: str, k: int = settings.default_k, roles: tuple[str, ...] = ("main", "core"),
           use_bm25: bool = True, use_rerank: bool = True) -> list[tuple[Document, float]]:
    """기본은 주 논문과 핵심 참고문헌 2편에서 찾습니다. 추가 참고문헌까지 보려면 roles에 "extra"를 더합니다.

    점수는 클수록 좋습니다 (use_rerank=True면 리랭커 관련도, False면 RRF 점수).
    """
    n = max(k, settings.rerank_candidates)
    rankings = [vector_search(query, n, roles)]
    if use_bm25:
        rankings.append(bm25_search(query, n, roles))
    candidates = merge_rankings(rankings, n)
    return rerank(query, [d for d, _ in candidates], k) if use_rerank else candidates[:k]


def cite(doc: Document) -> str:
    return f"{doc.metadata['title']} {doc.metadata['page']}쪽"
