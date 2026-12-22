import pytest

from docsrag.bm25 import BM25


def top(pipeline, question, mode):
    return pipeline.index.search(question, mode, limit=5)[0].section[-1]


def test_bm25_finds_exact_codes(pipeline):
    assert top(pipeline, "What is ERR-4012?", "bm25") == "Error codes"


def test_dense_finds_synonyms_that_bm25_misses(pipeline):
    assert top(pipeline, "hotel", "dense") == "Lodging"
    assert pipeline.index.search("hotel", "bm25", limit=5) == []


def test_hybrid_finds_both(pipeline):
    assert top(pipeline, "hotel", "hybrid") == "Lodging"
    assert top(pipeline, "ERR-4012", "hybrid") == "Error codes"


def test_rebuild_replaces_old_content(pipeline):
    before = pipeline.index.count()
    (pipeline.settings.docs_dir / "security.md").unlink()
    pipeline.ingest()
    assert 0 < pipeline.index.count() < before
    assert pipeline.index.search("ERR-4012", "bm25", limit=5) == []


def test_empty_folder_is_an_error_and_keeps_the_index(pipeline, tmp_path_factory):
    before = pipeline.index.count()
    pipeline.settings.docs_dir = tmp_path_factory.mktemp("empty")
    with pytest.raises(ValueError, match="No chunks"):
        pipeline.ingest()
    assert pipeline.index.count() == before


def test_tokenizer_keeps_identifiers_and_their_parts():
    tokens = BM25().tokenize("The SHA-256 keys")
    assert {"sha-256", "sha", "256", "key"} == set(tokens)


def test_bm25_weights_rise_with_repetition_and_fall_with_length():
    bm25 = BM25()
    once, twice, padded = bm25.encode_documents(
        ["visa form", "visa visa", "visa " + "filler words here " * 10]
    )
    [term] = bm25.encode_query("visa")[0]

    def weight(vector):
        return dict(zip(*vector, strict=True))[term]

    assert weight(twice) > weight(once) > weight(padded)
