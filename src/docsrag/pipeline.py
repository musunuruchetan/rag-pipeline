"""question -> hybrid search -> rerank -> enough evidence? -> write -> check citations"""

import logging
import time
from dataclasses import dataclass, field
from typing import Literal

from .chunking import Chunk, chunk_document
from .citations import Claim, RejectedClaim, check_claims
from .config import Settings
from .index import Index, SearchMode, connect
from .loading import load_folder
from .models import LocalEmbedder, LocalReranker, Reranker
from .writers import ExtractiveWriter, Writer, WriterError, create_writer

log = logging.getLogger(__name__)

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


class Pipeline:
    def __init__(
        self, settings: Settings, index: Index, reranker: Reranker, writer: Writer
    ) -> None:
        self.settings = settings
        self.index = index
        self.writer = writer
        self._reranker = reranker
        self._fallback = ExtractiveWriter(reranker)

    def ingest(self) -> tuple[int, int]:
        documents = list(load_folder(self.settings.docs_dir))
        chunks = [chunk for document in documents for chunk in chunk_document(document)]
        self.index.rebuild(chunks)
        return len(documents), len(chunks)

    def retrieve(self, question: str, mode: SearchMode = "hybrid") -> list[ScoredChunk]:
        candidates = self.index.search(question, mode, self.settings.candidates)
        return self.rerank(question, candidates)[: self.settings.top_k]

    def rerank(self, question: str, chunks: list[Chunk]) -> list[ScoredChunk]:
        scores = self._reranker.score(question, [c.indexed_text for c in chunks])
        scored = [ScoredChunk(c, s) for c, s in zip(chunks, scores, strict=True)]
        return sorted(scored, key=lambda item: -item.score)

    def ask(self, question: str) -> Answer:
        started = time.perf_counter()
        sources = self.retrieve(question)
        retrieved = time.perf_counter()

        def finish(status: Status, writer: str, **details) -> Answer:
            timings = {
                "retrieve": round((retrieved - started) * 1000),
                "write": round((time.perf_counter() - retrieved) * 1000),
            }
            claims = details.pop("claims", [])
            return Answer(status, claims, sources, writer, timings_ms=timings, **details)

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
