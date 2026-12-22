import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from .chunking import Chunk
from .config import Settings
from .index import SearchMode
from .pipeline import Pipeline, Status, build_pipeline

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class AskRequest(BaseModel):
    question: Question
    trace: bool = Field(default=False, description="Also say how each chunk was found")


class SearchRequest(BaseModel):
    question: Question
    mode: SearchMode = "hybrid"
    rerank: bool = True
    limit: int = Field(default=5, ge=1, le=20)


class SourceOut(BaseModel):
    number: int
    id: str
    document: str
    title: str
    section: list[str]
    text: str
    score: float | None


class CitationOut(BaseModel):
    source: int
    quote: str


class ClaimOut(BaseModel):
    text: str
    citations: list[CitationOut]


class RejectedOut(BaseModel):
    text: str
    reason: str


class CandidateOut(BaseModel):
    id: str
    meaning_rank: int | None
    keyword_rank: int | None
    final_rank: int


class TraceOut(BaseModel):
    question: tuple[float, float, float]
    searched: int
    candidates: list[CandidateOut]


class PointOut(BaseModel):
    id: str
    document: str
    title: str
    section: list[str]
    text: str
    position: tuple[float, float, float]


class MapResponse(BaseModel):
    kept: float = Field(description="Share of the variation that three dimensions still show")
    points: list[PointOut]


class AskResponse(BaseModel):
    status: Status
    claims: list[ClaimOut]
    rejected: list[RejectedOut]
    sources: list[SourceOut]
    writer: str
    notice: str | None
    timings_ms: dict[str, int]
    trace: TraceOut | None = None


class HealthResponse(BaseModel):
    status: str
    chunks: int
    writer: str


def source_out(number: int, chunk: Chunk, score: float | None) -> SourceOut:
    return SourceOut(
        number=number,
        id=chunk.chunk_id,
        document=chunk.doc_id,
        title=chunk.title,
        section=list(chunk.section),
        text=chunk.text,
        score=score,
    )


def create_app(load_pipeline: Callable[[], Pipeline] | None = None) -> FastAPI:
    def start() -> Pipeline:
        pipeline = load_pipeline() if load_pipeline else build_pipeline(Settings())
        if pipeline.index.count() == 0:
            log.warning("The index is empty. Reading the documents first, about a minute.")
            documents, chunks = pipeline.ingest()
            log.warning("Indexed %d documents as %d chunks.", documents, chunks)
        return pipeline

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.pipeline = await run_in_threadpool(start)
        yield

    app = FastAPI(title="docsrag", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=10_000)
    app.mount("/static", StaticFiles(directory=STATIC))

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    def health(request: Request) -> HealthResponse:
        pipeline: Pipeline = request.app.state.pipeline
        chunks = pipeline.index.count()
        if chunks == 0:
            raise HTTPException(503, "The index is empty.")
        return HealthResponse(status="ok", chunks=chunks, writer=pipeline.writer.name)

    # Plain functions, not async: FastAPI runs them in worker threads, so the CPU work of
    # the models does not freeze the server.
    @app.post("/api/ask")
    def ask(body: AskRequest, request: Request) -> AskResponse:
        pipeline: Pipeline = request.app.state.pipeline
        answer = pipeline.ask(body.question)
        trace = asdict(pipeline.trace(body.question, answer)) if body.trace else None
        return AskResponse(
            status=answer.status,
            claims=[ClaimOut(**claim.model_dump()) for claim in answer.claims],
            rejected=[RejectedOut(text=r.text, reason=r.reason) for r in answer.rejected],
            sources=[
                source_out(number, item.chunk, item.score)
                for number, item in enumerate(answer.sources, start=1)
            ],
            writer=answer.writer,
            notice=answer.notice,
            timings_ms=answer.timings_ms,
            trace=trace,
        )

    @app.get("/api/map")
    def document_map(request: Request) -> MapResponse:
        """Every chunk with a position in 3D. Chunks about similar things are roughly close."""
        found = request.app.state.pipeline.map()
        return MapResponse(
            kept=found.projection.kept,
            points=[
                PointOut(
                    id=chunk.chunk_id,
                    document=chunk.doc_id,
                    title=chunk.title,
                    section=list(chunk.section),
                    text=chunk.text,
                    position=position,
                )
                for chunk, position in found.points
            ],
        )

    @app.post("/api/search")
    def search(body: SearchRequest, request: Request) -> list[SourceOut]:
        """Retrieval on its own, to compare the search modes."""
        pipeline: Pipeline = request.app.state.pipeline
        chunks = pipeline.index.search(body.question, body.mode, pipeline.settings.candidates)
        if body.rerank:
            scored = [(i.chunk, i.score) for i in pipeline.rerank(body.question, chunks)]
        else:
            scored = [(chunk, None) for chunk in chunks]
        return [source_out(n, c, s) for n, (c, s) in enumerate(scored[: body.limit], start=1)]

    return app
