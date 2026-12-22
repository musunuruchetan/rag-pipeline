"""Does the right chunk come back? Compares every search mode and two ways of chunking.

A chunk is right if it contains a phrase that answers the question. That does not depend on
how the text was cut up, so the two chunking methods can be compared fairly.

    uv run python evals/retrieval_eval.py
"""

import random
import statistics
import time

from common import load_questions, save
from qdrant_client import QdrantClient

from docsrag.chunking import MAX_WORDS, Chunk, chunk_document, make_chunk
from docsrag.config import Settings
from docsrag.index import Index
from docsrag.loading import Document, load_folder
from docsrag.models import LocalEmbedder, LocalReranker

DEPTH = 10  # ranks looked at for MRR


def fixed_size_chunks(document: Document) -> list[Chunk]:
    """The usual baseline: a window of words that ignores headings, with some overlap."""
    words = " ".join(block.text for block in document.blocks).split()
    overlap = MAX_WORDS // 6
    step = MAX_WORDS - overlap
    windows = [words[i : i + MAX_WORDS] for i in range(0, max(len(words) - overlap, 1), step)]
    return [make_chunk(document, (), " ".join(w), i) for i, w in enumerate(windows)]


def interval(values: list[float]) -> list[float]:
    """95% bootstrap confidence interval of the mean."""
    rng = random.Random(0)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(5000))
    return [round(means[125], 3), round(means[4874], 3)]


def main() -> None:
    settings = Settings(_env_file=None)
    embedder = LocalEmbedder(settings.embedding_model, settings.model_cache)
    reranker = LocalReranker(settings.reranker_model, settings.model_cache)
    questions = [q for q in load_questions() if q.evidence]
    documents = list(load_folder(settings.docs_dir))
    rows, ranks_by_system = [], {}

    for chunking, split in (("headings", chunk_document), ("fixed size", fixed_size_chunks)):
        chunks = [chunk for document in documents for chunk in split(document)]
        index = Index(QdrantClient(":memory:"), "eval", embedder)
        index.rebuild(chunks)
        for mode in ("bm25", "dense", "hybrid"):
            for rerank in (False, True):
                ranks, seconds = [], []
                for question in questions:
                    started = time.perf_counter()
                    found = index.search(question.question, mode, settings.candidates)
                    if rerank:
                        scores = reranker.score(
                            question.question, [chunk.indexed_text for chunk in found]
                        )
                        order = sorted(zip(scores, found, strict=True), key=lambda x: -x[0])
                        found = [chunk for _, chunk in order]
                    seconds.append(time.perf_counter() - started)
                    hits = (i for i, c in enumerate(found, start=1) if question.answered_by(c))
                    ranks.append(next(hits, None))
                system = f"{mode}{' + rerank' if rerank else ''}, {chunking}"
                ranks_by_system[system] = ranks
                test = [r for r, q in zip(ranks, questions, strict=True) if q.split == "test"]
                rows.append(
                    {
                        "system": system,
                        "chunks": len(chunks),
                        **scores_of(ranks),
                        "median_ms": round(statistics.median(seconds) * 1000),
                        "test_half": scores_of(test),
                    }
                )
                print(rows[-1], flush=True)

    ours = ranks_by_system["hybrid + rerank, headings"]
    comparisons = {
        other: interval([hit(a, 5) - hit(b, 5) for a, b in zip(ours, ranks, strict=True)])
        for other, ranks in ranks_by_system.items()
        if ranks is not ours
    }
    by_kind = {
        system: {
            kind: round(
                statistics.fmean(
                    hit(r, 5) for r, q in zip(ranks, questions, strict=True) if q.kind == kind
                ),
                3,
            )
            for kind in ("exact", "paraphrase", "number")
        }
        for system, ranks in ranks_by_system.items()
        if system.endswith("headings")
    }
    misses = [
        {"question": q.question, "rank": r}
        for q, r in zip(questions, ours, strict=True)
        if r is None or r > 5
    ]
    print(by_kind, misses, comparisons, sep="\n")
    save(
        "retrieval.json",
        {
            "questions": len(questions),
            "documents": len(documents),
            "models": [settings.embedding_model, settings.reranker_model],
            "systems": rows,
            "hit_at_5_by_kind": by_kind,
            "hit_at_5_gain_of_hybrid_rerank_headings_95ci": comparisons,
            "missed_in_top_5": misses,
        },
    )


def hit(rank: int | None, depth: int) -> float:
    return float(rank is not None and rank <= depth)


def scores_of(ranks: list[int | None]) -> dict[str, float]:
    return {
        "hit_at_1": round(statistics.fmean(hit(r, 1) for r in ranks), 3),
        "hit_at_5": round(statistics.fmean(hit(r, 5) for r in ranks), 3),
        "mrr_at_10": round(statistics.fmean(1 / r if hit(r, DEPTH) else 0.0 for r in ranks), 3),
        "found_in_candidates": round(statistics.fmean(r is not None for r in ranks), 3),
    }


if __name__ == "__main__":
    main()
