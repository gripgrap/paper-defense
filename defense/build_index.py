"""논문을 읽어 벡터 저장소를 만듭니다. 다시 실행하면 처음부터 새로 만듭니다.

실행: uv run python -m defense.build_index
      uv run python -m defense.build_index --dry-run   (API 없이 쪽수와 청크만 확인)
"""
import argparse
import time
from collections import Counter

from langchain_core.documents import Document

from .config import require_api_key
from .ingest import load_all
from .models import get_vector_store
from .papers import current_papers
from .retrieval import clear_bm25_index


def save_chunks(chunks: list[Document]) -> None:
    """새 글을 모두 넣은 뒤에 옛 글을 지웁니다. 임베딩이 실패해도 옛 색인이 남습니다."""
    store = get_vector_store()
    old = set(store.get(include=[])["ids"])
    ids = [c.metadata["chunk_id"] for c in chunks]
    try:
        store.add_documents(chunks, ids=ids)
    except Exception:       # 넣다가 멈췄으면 새로 들어간 글을 빼서 옛 색인만 남깁니다
        added = set(store.get(include=[])["ids"]) - old
        if added:
            store.delete(ids=sorted(added))
        raise
    finally:
        clear_bm25_index()
    if old - set(ids):
        store.delete(ids=sorted(old - set(ids)))
        clear_bm25_index()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    pages, chunks = load_all()
    page_counts = Counter(p.metadata["paper_id"] for p in pages)
    chunk_counts = Counter(c.metadata["paper_id"] for c in chunks)
    for p in current_papers():
        print(f"{p.role:5} {p.id:10} {page_counts[p.id]:>3}쪽 -> 청크 {chunk_counts[p.id]:>3}개")
    print(f"전체 {len(pages)}쪽 -> 청크 {len(chunks)}개")
    if args.dry_run:
        return

    require_api_key()
    start = time.perf_counter()
    save_chunks(chunks)
    print(f"저장 완료: {len(chunks)}개, {time.perf_counter() - start:.1f}초")


if __name__ == "__main__":
    main()
