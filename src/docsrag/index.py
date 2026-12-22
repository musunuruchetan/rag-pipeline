"""The Qdrant collection: one dense and one BM25 vector per chunk."""

import threading
from collections.abc import Sequence
from dataclasses import asdict
from itertools import batched
from typing import Literal

from qdrant_client import QdrantClient, models

from .bm25 import BM25
from .chunking import Chunk
from .config import Settings
from .models import Embedder

SearchMode = Literal["bm25", "dense", "hybrid"]
# Standard constant from the RRF paper. Higher values flatten the gap between ranks.
RRF_K = 60


def connect(settings: Settings) -> QdrantClient:
    if settings.qdrant_url:
        return QdrantClient(url=settings.qdrant_url)
    return QdrantClient(path=str(settings.qdrant_path), force_disable_check_same_thread=True)


class Index:
    def __init__(self, client: QdrantClient, collection: str, embedder: Embedder) -> None:
        self._client = client
        self._collection = collection
        self._embedder = embedder
        self._bm25 = BM25()
        # The in-process version of Qdrant is not safe to use from several threads at once.
        self._lock = threading.Lock()

    def count(self) -> int:
        with self._lock:
            if not self._client.collection_exists(self._collection):
                return 0
            return self._client.count(self._collection).count

    def embed_query(self, question: str) -> list[float]:
        return self._embedder.embed_query(question)

    def vectors(self, limit: int) -> list[tuple[Chunk, list[float]]]:
        """Stored chunks with their dense vectors, for the map."""
        with self._lock:
            points, _ = self._client.scroll(
                self._collection, limit=limit, with_payload=True, with_vectors=["dense"]
            )
        return [(_to_chunk(point.payload), point.vector["dense"]) for point in points]

    def rebuild(self, chunks: Sequence[Chunk]) -> None:
        """Embed first and replace the collection last, so a failed run keeps the old index."""
        if not chunks:
            raise ValueError("No chunks to index. Is the docs folder empty?")
        texts = [chunk.indexed_text for chunk in chunks]
        dense = self._embedder.embed_documents(texts)
        sparse = self._bm25.encode_documents(texts)
        points = [
            models.PointStruct(
                id=chunk.chunk_id,
                vector={
                    "dense": dense_vector,
                    "bm25": models.SparseVector(indices=indices, values=values),
                },
                payload=asdict(chunk),
            )
            for chunk, dense_vector, (indices, values) in zip(chunks, dense, sparse, strict=True)
        ]
        with self._lock:
            if self._client.collection_exists(self._collection):
                self._client.delete_collection(self._collection)
            self._client.create_collection(
                self._collection,
                vectors_config={
                    "dense": models.VectorParams(
                        size=self._embedder.size, distance=models.Distance.COSINE
                    )
                },
                sparse_vectors_config={
                    "bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)
                },
            )
            for batch in batched(points, 128):
                self._client.upsert(self._collection, points=list(batch), wait=True)

    def search(self, question: str, mode: SearchMode, limit: int) -> list[Chunk]:
        searches = {}
        if mode != "bm25":
            searches["dense"] = self._embedder.embed_query(question)
        if mode != "dense":
            indices, values = self._bm25.encode_query(question)
            searches["bm25"] = models.SparseVector(indices=indices, values=values)

        with self._lock:
            if mode == "hybrid":
                # BM25 and cosine scores are on different scales, so they cannot be added.
                # Reciprocal rank fusion ignores scores and combines positions instead.
                response = self._client.query_points(
                    self._collection,
                    prefetch=[
                        models.Prefetch(query=query, using=name, limit=limit)
                        for name, query in searches.items()
                    ],
                    query=models.RrfQuery(rrf=models.Rrf(k=RRF_K)),
                    limit=limit,
                )
            else:
                [(name, query)] = searches.items()
                response = self._client.query_points(
                    self._collection, query=query, using=name, limit=limit
                )
        return [_to_chunk(point.payload) for point in response.points]


def _to_chunk(payload: dict) -> Chunk:
    return Chunk(**{**payload, "section": tuple(payload["section"])})
