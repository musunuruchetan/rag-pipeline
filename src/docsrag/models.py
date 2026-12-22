"""The two local models. Both are small ONNX models that run on a CPU without a key."""

from pathlib import Path
from typing import Protocol

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder


class Embedder(Protocol):
    size: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class LocalEmbedder:
    """Reads the question and each chunk separately, so chunks can be embedded in advance."""

    def __init__(self, model: str, cache: Path) -> None:
        self._model = TextEmbedding(model, cache_dir=str(cache))
        self.size = self._model.embedding_size

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.passage_embed(texts, batch_size=32)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


class LocalReranker:
    """Reads the question and a chunk together. More accurate, too slow for every chunk."""

    def __init__(self, model: str, cache: Path) -> None:
        self._model = TextCrossEncoder(model, cache_dir=str(cache))

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, texts)] if texts else []
