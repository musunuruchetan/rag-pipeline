"""question -> hybrid search -> rerank -> enough evidence? -> write -> check citations"""

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Literal

from .chunking import Chunk, chunk_document
from .citations import Claim, RejectedClaim, check_claims
from .config import Settings
from .index import Index, SearchMode, connect
from .loading import load_folder
from .map import Point, Projection
from .models import LocalEmbedder, LocalReranker, Reranker
from .writers import ExtractiveWriter, Writer, WriterError, create_writer

log = logging.getLogger(__name__)

# Drawing more than this gets slow in a browser. Larger collections show the first part.
MAP_LIMIT = 5000

Status = Literal["answered", "no_evidence", "failed_checks"]


@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk
    score: float


@dataclass(frozen=True)
class Answer:
    status: Status
    claims: list[Claim]
    sources: list[ScoredChunk]
    writer: str
    rejected: list[RejectedClaim] = field(default_factory=list)
    notice: str | None = None
    timings_ms: dict[str, int] = field(default_factory=dict)
    candidates: list[ScoredChunk] = field(default_factory=list)  # sources are the best of these


@dataclass(frozen=True)
class DocumentMap:
    projection: Projection
    points: list[tuple[Chunk, Point]]


@dataclass(frozen=True)
class Candidate:
    """How one chunk travelled through the search. Ranks start at 1."""

    id: str
    meaning_rank: int | None  # None: this search did not find it
    keyword_rank: int | None
    final_rank: int


@dataclass(frozen=True)
class Trace:
    question: Point
    searched: int  # different chunks found by the two searches together, before the merge
    candidates: list[Candidate]


class Pipeline:
    def __init__(
        self, settings: Settings, index: Index, reranker: Reranker, writer: Writer
    ) -> None:
        self.settings = settings
        self.index = index
        self.writer = writer
        self._reranker = reranker
        self._fallback = ExtractiveWriter(reranker)
        self._map: DocumentMap | None = None
        self._map_lock = threading.Lock()

    def ingest(self) -> tuple[int, int]:
        documents = list(load_folder(self.settings.docs_dir))
        chunks = [chunk for document in documents for chunk in chunk_document(document)]
        self.index.rebuild(chunks)
        self._map = None
        return len(documents), len(chunks)

    def retrieve(self, question: str, mode: SearchMode = "hybrid") -> list[ScoredChunk]:
        candidates = self.index.search(question, mode, self.settings.candidates)
        return self.rerank(question, candidates)[: self.settings.top_k]

    def rerank(self, question: str, chunks: list[Chunk]) -> list[ScoredChunk]:
        scores = self._reranker.score(question, [c.indexed_text for c in chunks])
        scored = [ScoredChunk(c, s) for c, s in zip(chunks, scores, strict=True)]
        return sorted(scored, key=lambda item: -item.score)

    def map(self) -> DocumentMap:
        with self._map_lock:
            if self._map is None:
                stored = self.index.vectors(MAP_LIMIT)
                projection = Projection.fit([vector for _, vector in stored])
                points = [(chunk, projection.place(vector)) for chunk, vector in stored]
                self._map = DocumentMap(projection, points)
            return self._map

    def trace(self, question: str, answer: Answer) -> Trace:
        """Which search found each candidate. Repeats the two searches one at a time, because
        the merged result does not say where a chunk came from."""
        limit = self.settings.candidates
        meaning, keyword = (
            {chunk.chunk_id: rank for rank, chunk in enumerate(found, start=1)}
            for found in (
                self.index.search(question, "dense", limit),
                self.index.search(question, "bm25", limit),
            )
        )
        candidates = [
            Candidate(
                i.chunk.chunk_id, meaning.get(i.chunk.chunk_id), keyword.get(i.chunk.chunk_id), n
            )
            for n, i in enumerate(answer.candidates, start=1)
        ]
        place = self.map().projection.place(self.index.embed_query(question))
        return Trace(place, len(meaning.keys() | keyword.keys()), candidates)

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        found = self.index.search(question, "hybrid", self.settings.candidates)
        candidates = self.rerank(question, found)
        sources = candidates[: self.settings.top_k]
        retrieved = time.perf_counter()

        def finish(status: Status, writer: str, **details) -> Answer:
            timings = {
                "retrieve": round((retrieved - started) * 1000),
                "write": round((time.perf_counter() - retrieved) * 1000),
            }
            claims = details.pop("claims", [])
            return Answer(
                status,
                claims,
                sources,
                writer,
                timings_ms=timings,
                candidates=candidates,
                **details,
            )

        # Refuse before calling a model: it is cheaper, and a model given weak evidence is
        # more likely to invent something.
        if not sources or sources[0].score < self.settings.relevance_threshold():
            return finish("no_evidence", self.writer.name)

        chunks = [item.chunk for item in sources]
        writer, notice = self.writer, None
        try:
            draft = writer.write(question, chunks)
        except WriterError as error:
            log.warning("Falling back to quotes: %s", error)
            writer = self._fallback
            notice = "The language model was unavailable, so this shows quotes instead."
            draft = writer.write(question, chunks)

        if not draft.answerable or not draft.claims:
            return finish("no_evidence", writer.name, notice=notice)
        kept, rejected = check_claims(draft.claims, chunks)
        status: Status = "answered" if kept else "failed_checks"
        return finish(status, writer.name, claims=kept, rejected=rejected, notice=notice)


def build_pipeline(settings: Settings) -> Pipeline:
    index = Index(
        connect(settings),
        settings.collection,
        LocalEmbedder(settings.embedding_model, settings.model_cache),
    )
    reranker = LocalReranker(settings.reranker_model, settings.model_cache)
    return Pipeline(settings, index, reranker, create_writer(settings, reranker))
