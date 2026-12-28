"""모델과 벡터 저장소 연결."""
from functools import lru_cache

import requests
from langchain_chroma import Chroma
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from .config import settings


@lru_cache
def get_llm(model: str | None = None, effort: str | None = None) -> ChatOpenAI:
    # effort는 생각하는 길이입니다. None이면 모델 기본값을 씁니다
    # 생각하는 과정에도 토큰을 쓰므로 1024보다 넉넉하게 둡니다
    model = model or settings.llm_model
    base_url, api_key = settings.base_url, settings.api_key
    if settings.llm_base_url and model == settings.llm_model:
        base_url, api_key = settings.llm_base_url, settings.llm_api_key or "none"
    # gpt-oss-20b는 생각이 길어지면 토큰을 다 쓰고 빈 답을 내므로 모든 단계에서 짧게 생각하게 합니다
    if "gpt-oss-20b" in model:
        effort = effort or "low"
    options = {"reasoning_effort": effort} if effort else {}
    # EXAONE은 짧은 예/아니오에도 생각만 하다가 토큰을 다 쓸 때가 있어서 바로 답하게 합니다
    if "EXAONE-4.5" in model:
        options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
    return ChatOpenAI(base_url=base_url, api_key=api_key, model=model, temperature=0, max_tokens=2048, timeout=120,
                      **options)


def check_served_model() -> None:
    """직접 서빙한 서버에 RNGD_MODEL이 있는지 봅니다. 이름이 달라도 오류 없이 자기 모델로 답하는 서버가 있습니다."""
    if not settings.llm_base_url:
        return
    response = requests.get(f"{settings.llm_base_url}/models", timeout=10,
                            headers={"Authorization": f"Bearer {settings.llm_api_key or 'none'}"})
    response.raise_for_status()
    served = [m["id"] for m in response.json()["data"]]
    if settings.llm_model not in served:
        raise SystemExit(f"RNGD_MODEL은 {settings.llm_model}인데 RNGD_LLM_BASE_URL의 서버에는 {', '.join(served)}만 있습니다. "
                         ".env에서 모델 이름을 맞추거나 RNGD_LLM_BASE_URL 줄을 지워 주세요.")


@lru_cache
def get_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(base_url=settings.base_url, api_key=settings.api_key,
                            model=settings.embedding_model, chunk_size=32,
                            check_embedding_ctx_length=False)   # 텍스트를 그대로 보냅니다


@lru_cache
def get_vector_store() -> Chroma:
    return Chroma(collection_name=settings.collection_name, embedding_function=get_embeddings(),
                  persist_directory=str(settings.chroma_dir),
                  collection_configuration={"hnsw": {"space": "cosine"}})
