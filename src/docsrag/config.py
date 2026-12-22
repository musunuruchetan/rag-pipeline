from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["auto", "anthropic", "openai", "extractive"]


class Settings(BaseSettings):
    """All settings can be set as environment variables or in a .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    docs_dir: Path = Path("data/handbook")
    collection: str = "docs"
    # Set QDRANT_URL to use a Qdrant server. Without it, Qdrant runs inside this process.
    qdrant_url: str | None = None
    qdrant_path: Path = Path(".qdrant")

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    model_cache: Path = Path(".models")  # both models are downloaded here once, about 150 MB

    # How many results each search returns, and how many survive reranking.
    candidates: int = 30
    top_k: int = 6
    # Below this reranker score the system says it cannot answer. Left empty, it depends on
    # the writer: see relevance_threshold.
    min_relevance: float | None = None

    llm_provider: Provider = "auto"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-6"
    openai_api_key: str | None = None
    openai_model: str = "gpt-6-luna"

    def resolved_provider(self) -> Literal["anthropic", "openai", "extractive"]:
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.anthropic_api_key:
            return "anthropic"
        if self.openai_api_key:
            return "openai"
        return "extractive"

    def relevance_threshold(self) -> float:
        """Chosen on the "dev" questions with evals/answer_eval.py --tune.

        A language model can still decline after reading the sources, so it only needs the
        hopeless questions filtered out. Quoting has no second line of defence.
        """
        if self.min_relevance is not None:
            return self.min_relevance
        return -3.0 if self.resolved_provider() == "extractive" else -7.0
