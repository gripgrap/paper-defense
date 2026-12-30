"""환경 변수와 설정값."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
# 터미널에서 지정한 시연 모드는 .env 기본값보다 우선합니다.
_rehearsal = os.getenv("DEFENSE_REHEARSAL")
load_dotenv(PROJECT_DIR / ".env", override=True)


@dataclass(frozen=True)
class Settings:
    base_url: str = os.getenv("RNGD_BASE_URL", "https://endpoint.access.furiosa.dev/v1")
    api_key: str = os.getenv("RNGD_API_KEY", "")
    # 질문·판정 모델만 직접 서빙한 서버로 보낼 때 씁니다. 비워 두면 위의 Endpoint를 씁니다
    llm_base_url: str = os.getenv("RNGD_LLM_BASE_URL", "")
    llm_api_key: str = os.getenv("RNGD_LLM_API_KEY", "")
    llm_model: str = os.getenv("RNGD_MODEL", "furiosa-ai/gpt-oss-120b")
    check_model: str = os.getenv("RNGD_CHECK_MODEL", "furiosa-ai/gemma-4-31B-it-FP8-block")
    embedding_model: str = "furiosa-ai/Qwen3-Embedding-8B"
    reranker_model: str = "furiosa-ai/Qwen3-Reranker-8B"

    papers_dir: Path = PROJECT_DIR / "data" / "papers"
    library_path: Path = PROJECT_DIR / "data" / "library.json"   # 화면에서 올린 논문 목록
    parsed_dir: Path = PROJECT_DIR / "data" / "parsed"      # Docling으로 읽은 결과
    chroma_dir: Path = PROJECT_DIR / "chroma_db"
    collection_name: str = "paper_defense"

    rehearsal: bool = (_rehearsal if _rehearsal is not None else os.getenv("DEFENSE_REHEARSAL")) == "1"
    source_scope: bool = os.getenv("DEFENSE_SOURCE_SCOPE") == "1"
    link_tables: bool = os.getenv("DEFENSE_LINK_TABLES") == "1"
    main_first: bool = os.getenv("DEFENSE_MAIN_FIRST") == "1"

    chunk_size: int = 1200     # 글자 수
    chunk_overlap: int = 150
    default_k: int = 4
    rerank_candidates: int = 20


settings = Settings()


def require_api_key() -> None:
    if not settings.api_key or settings.api_key == "your-api-key":
        raise SystemExit("API 키가 없습니다. .env.example을 .env로 복사하고 RNGD_API_KEY를 넣어 주세요.")
