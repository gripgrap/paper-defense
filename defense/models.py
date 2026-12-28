"""모델과 벡터 저장소 연결."""
from functools import lru_cache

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
