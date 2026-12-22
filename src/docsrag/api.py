import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints

from .chunking import Chunk
from .config import Settings
from .index import SearchMode
from .pipeline import Pipeline, Status, build_pipeline

log = logging.getLogger(__name__)
PAGE = Path(__file__).parent / "static" / "index.html"

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class AskRequest(BaseModel):
    question: Question


class SearchRequest(BaseModel):
    question: Question
    mode: SearchMode = "hybrid"
    rerank: bool = True
    limit: int = Field(default=5, ge=1, le=20)


class SourceOut(BaseModel):
    number: int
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


class AskResponse(BaseModel):
    status: Status
    claims: list[ClaimOut]
    rejected: list[RejectedOut]
    sources: list[SourceOut]
    writer: str
    notice: str | None
    timings_ms: dict[str, int]


class HealthResponse(BaseModel):
    status: str
    chunks: int
    writer: str


def source_out(number: int, chunk: Chunk, score: float | None) -> SourceOut:
    return SourceOut(
        number=number,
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

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE)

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
        answer = request.app.state.pipeline.ask(body.question)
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
