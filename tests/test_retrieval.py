from langchain_core.documents import Document

from defense import retrieval as r


def doc(i, text=""):
    return Document(page_content=text, metadata={"chunk_id": i, "role": "main"})


def test_rrf_merges_duplicates_and_prefers_chunks_found_by_both():
    merged = r.merge_rankings([[doc("a"), doc("b")], [doc("c"), doc("b")]], k=3)
    assert [d.metadata["chunk_id"] for d, _ in merged] == ["b", "a", "c"]


def test_tokenize_keeps_numbers_and_names():
    assert r.tokenize("F1 of 79.0, f_aligned (co-occurrence)") == ["f1", "of", "79.0", "f_aligned", "co-occurrence"]


def test_bm25_finds_exact_terms(monkeypatch):
    texts = ["the model scored 59.4 without f_aligned", "a table of datasets", "weather is nice", "other words here"]

    class Store:
        def get(self, **_):
            return {"documents": texts, "metadatas": [{"chunk_id": str(i), "role": "main"} for i in range(4)]}

    monkeypatch.setattr(r, "get_vector_store", Store)
    r._bm25_index.cache_clear()
    found = r.bm25_search("f_aligned 59.4", 3, ("main",))
    r._bm25_index.cache_clear()
    assert [d.metadata["chunk_id"] for d in found] == ["0"]
