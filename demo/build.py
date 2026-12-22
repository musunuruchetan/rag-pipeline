"""Builds the public demo: a static website that needs no server.

    uv run python demo/build.py        # writes _site/
    cd demo && npm ci && npm run bundle

The documents are read, cut and embedded here with the normal Python code. The browser only
has to embed the question, search and rerank (demo/search.js).
"""

import json
import shutil
from pathlib import Path

import numpy as np

import docsrag
from docsrag.bm25 import STOPWORDS
from docsrag.config import Settings
from docsrag.pipeline import build_pipeline

HERE = Path(__file__).parent
STATIC = Path(docsrag.__file__).parent / "static"
SITE = HERE.parent / "_site"


def main() -> None:
    # Fixed settings, so that a key in .env does not change the demo.
    settings = Settings(llm_provider="extractive")
    pipeline = build_pipeline(settings)
    pipeline.ingest()
    found = pipeline.map()
    stored = pipeline.index.vectors(len(found.points) + 1)
    if len(stored) != len(found.points):
        raise SystemExit("There are more chunks than the map can show.")

    # Words with the chunks that contain them: [chunk, weight, chunk, weight, ...]
    terms: dict[str, list[float]] = {}
    for number, weights in enumerate(
        pipeline.index.bm25.weigh([chunk.indexed_text for chunk, _ in stored])
    ):
        for term, weight in weights.items():
            terms.setdefault(term, []).extend((number, round(weight, 4)))

    # One byte per number instead of four. The difference in the search is tiny.
    vectors = np.array([vector for _, vector in stored])
    vectors = np.round(vectors / np.abs(vectors).max(axis=1, keepdims=True) * 127).astype(np.int8)

    if SITE.exists():
        shutil.rmtree(SITE)
    shutil.copytree(STATIC, SITE)
    shutil.copy(HERE / "backend.js", SITE / "backend.js")
    page = (SITE / "index.html").read_text(encoding="utf-8")
    (SITE / "index.html").write_text(page.replace('"/static/', '"./'), encoding="utf-8")
    (SITE / "vectors.bin").write_bytes(vectors.tobytes())
    data = {
        "kept": found.projection.kept,
        "mean": found.projection.mean.round(6).tolist(),
        "axes": found.projection.axes.round(6).tolist(),
        "scale": found.projection.scale,
        "settings": {
            "candidates": settings.candidates,
            "top_k": settings.top_k,
            "min_relevance": settings.relevance_threshold(),
        },
        "stopwords": sorted(STOPWORDS),
        "terms": terms,
        "points": [
            {
                "id": chunk.chunk_id,
                "document": chunk.doc_id,
                "title": chunk.title,
                "section": chunk.section,
                "text": chunk.text,
                "label": chunk.file_label,
                "position": position,
            }
            for chunk, position in found.points
        ],
    }
    (SITE / "data.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {len(stored)} passages to {SITE}")


if __name__ == "__main__":
    main()
