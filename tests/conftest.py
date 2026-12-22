"""Fakes for the two neural models, so tests need no downloads and give the same result
every time. Qdrant, chunking, BM25 and the citation checks are the real thing."""

import math

import pytest
from qdrant_client import QdrantClient

from docsrag.bm25 import BM25
from docsrag.config import Settings
from docsrag.index import Index
from docsrag.pipeline import Pipeline
from docsrag.writers import ExtractiveWriter

# Words that mean the same thing share a dimension, like a tiny embedding model.
CONCEPTS = {"hotel": 0, "lodging": 0, "meal": 1, "food": 1, "laptop": 2, "computer": 2}


class FakeEmbedder:
    size = 4

    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text):
        vector = [0.0, 0.0, 0.0, 0.1]
        for word in text.lower().replace(".", " ").split():
            if (dimension := CONCEPTS.get(word)) is not None:
                vector[dimension] += 1
        length = math.hypot(*vector)
        return [value / length for value in vector]


class FakeReranker:
    """Scores by shared words and concepts. Zero overlap scores -5."""

    def score(self, query, texts):
        return [self._score(query, text) for text in texts]

    def _score(self, query, text):
        def terms(value):
            stems = set(BM25().tokenize(value))
            return stems | {f"concept-{CONCEPTS[s]}" for s in stems if s in CONCEPTS}

        return 2.0 * len(terms(query) & terms(text)) - 5


HANDBOOK = {
    "expenses.md": """---
title: "Expense Policy"
---
## Lodging

Lodging is reimbursed up to $300 USD per night. Book at least 7 days ahead.

## Food

| Trip | Daily limit |
|------|-------------|
| Domestic | $120 |
| International | $150 |
""",
    "security.md": """# Security

## Lost devices

Report a lost laptop to panic@example.com within 1 hour.

## Error codes

Code ERR-4012 means the token has expired.
""",
}


@pytest.fixture
def settings(tmp_path):
    for name, text in HANDBOOK.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    # _env_file=None keeps a developer's own .env out of the tests.
    return Settings(
        _env_file=None, docs_dir=tmp_path, llm_provider="extractive", min_relevance=-4.0
    )


@pytest.fixture
def index():
    return Index(QdrantClient(":memory:"), "test", FakeEmbedder())


@pytest.fixture
def pipeline(settings, index):
    reranker = FakeReranker()
    pipeline = Pipeline(settings, index, reranker, ExtractiveWriter(reranker))
    pipeline.ingest()
    return pipeline
