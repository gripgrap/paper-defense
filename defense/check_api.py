"""필요한 모델 4개가 응답하는지 확인합니다.

실행: uv run python -m defense.check_api
"""
import time

from langchain_core.documents import Document

from .config import require_api_key, settings
from .models import check_served_model, get_embeddings, get_llm
from .retrieval import rerank


def _chat(model: str) -> str:
    answer = get_llm(model).invoke("대한민국의 수도는 어디인가요? 한 단어로 답하세요.").content.strip()
    if not answer:
        raise RuntimeError("답변이 비어 있습니다. max_tokens를 늘려 보세요.")
    return answer[:60]


def _rerank() -> str:
    docs = [Document(page_content="The weather is sunny."), Document(page_content="Seoul is the capital of Korea.")]
    best, score = rerank("한국의 수도는?", docs, 1)[0]
    if best is not docs[1]:
        raise RuntimeError("관련 있는 문장을 1위로 고르지 못했습니다.")
    return f"관련도 {score:.3f}"


def main() -> None:
    require_api_key()
    check_served_model()
    checks = [
        ("질문·판정", settings.llm_model, lambda: _chat(settings.llm_model)),
        ("모순 재확인", settings.check_model, lambda: _chat(settings.check_model)),
        ("임베딩", settings.embedding_model, lambda: f"{len(get_embeddings().embed_query('안녕하세요'))}차원"),
        ("리랭커", settings.reranker_model, _rerank),
    ]
    failed = 0
    for name, model, check in checks:
        start = time.perf_counter()
        try:
            print(f"성공  {name} ({model}): {check()} / {time.perf_counter() - start:.1f}초")
        except Exception as e:      # 하나가 실패해도 나머지를 계속 확인합니다
            failed += 1
            print(f"실패  {name} ({model}): {type(e).__name__}: {str(e)[:200]}")
    if failed:
        raise SystemExit(f"{failed}개 모델에 연결하지 못했습니다.")


if __name__ == "__main__":
    main()
