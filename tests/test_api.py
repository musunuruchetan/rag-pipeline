import pytest
from fastapi.testclient import TestClient

from docsrag.api import create_app
from docsrag.config import Settings


@pytest.fixture
def client(pipeline):
    with TestClient(create_app(lambda: pipeline)) as client:
        yield client


def test_ask_returns_an_answer_whose_citation_points_at_a_source(client):
    body = client.post("/api/ask", json={"question": "What is the lodging limit?"}).json()
    assert body["status"] == "answered"
    citation = body["claims"][0]["citations"][0]
    source = body["sources"][citation["source"] - 1]
    assert source["number"] == citation["source"]
    assert citation["quote"] in source["text"]
    assert source["document"] == "expenses.md"


def test_search_modes(client):
    request = {"question": "ERR-4012", "mode": "bm25", "rerank": False, "limit": 1}
    [result] = client.post("/api/search", json=request).json()
    assert result["section"][-1] == "Error codes"
    assert result["score"] is None


@pytest.mark.parametrize("question", ["", "  a ", "x" * 501])
def test_bad_questions_are_rejected(client, question):
    assert client.post("/api/ask", json={"question": question}).status_code == 422


def test_health_and_page(client):
    assert client.get("/api/health").json()["chunks"] > 0
    assert "<title>" in client.get("/").text


def test_empty_index_is_filled_at_startup(settings, index):
    from conftest import FakeReranker

    from docsrag.pipeline import Pipeline
    from docsrag.writers import ExtractiveWriter

    reranker = FakeReranker()
    fresh = Pipeline(settings, index, reranker, ExtractiveWriter(reranker))
    with TestClient(create_app(lambda: fresh)) as client:
        assert client.get("/api/health").json()["chunks"] == 4


def test_provider_follows_the_key_that_is_set():
    def provider(**values):
        return Settings(_env_file=None, **values).resolved_provider()

    assert provider(anthropic_api_key=None, openai_api_key=None) == "extractive"
    assert provider(anthropic_api_key="k", openai_api_key="k") == "anthropic"
    assert provider(anthropic_api_key=None, openai_api_key="k") == "openai"
    assert provider(anthropic_api_key="k", llm_provider="extractive") == "extractive"
