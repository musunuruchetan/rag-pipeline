"""The real SDK clients against a local stand-in for each API, so that the requests they
send and the replies they parse are exercised without a key."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import anthropic
import openai
import pytest

from docsrag.chunking import Chunk
from docsrag.writers import AnthropicWriter, OpenAIWriter, WriterError

SOURCES = [Chunk("1", "a.md", "Travel", ("Hotels",), "Up to $300 per night.")]
DRAFT = {
    "answerable": True,
    "claims": [
        {
            "text": "The limit is $300.",
            "citations": [{"source": 1, "quote": "Up to $300 per night"}],
        }
    ],
}


@pytest.fixture
def api():
    """A server that replies with api.reply and records what it was sent."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            server.requests.append((self.path, json.loads(self.rfile.read(size))))
            status, body = server.reply
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.requests = []
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def anthropic_writer(api):
    client = anthropic.Anthropic(api_key="test", base_url=api.url, max_retries=0)
    return AnthropicWriter("claude-opus-5-6", client)


def openai_writer(api):
    client = openai.OpenAI(api_key="test", base_url=f"{api.url}/v1", max_retries=0)
    return OpenAIWriter("gpt-6-luna", client)


def anthropic_reply(text, stop_reason="end_turn"):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def openai_reply(content, status="completed"):
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-6-luna",
        "status": status,
        "output": [
            {
                "id": "m",
                "type": "message",
                "role": "assistant",
                "status": status,
                "content": [content],
            }
        ],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


def output_text(text):
    return {"type": "output_text", "text": text, "annotations": []}


def test_anthropic(api):
    api.reply = 200, anthropic_reply(json.dumps(DRAFT))
    draft = anthropic_writer(api).write("Hotel limit?", SOURCES)
    assert draft.model_dump() == DRAFT
    [(path, body)] = api.requests
    assert path.startswith("/v1/messages")
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["effort"] == "medium"
    assert "Up to $300 per night." in json.dumps(body["messages"])


def test_openai(api):
    api.reply = 200, openai_reply(output_text(json.dumps(DRAFT)))
    draft = openai_writer(api).write("Hotel limit?", SOURCES)
    assert draft.model_dump() == DRAFT
    [(path, body)] = api.requests
    assert path == "/v1/responses"
    assert body["text"]["format"]["type"] == "json_schema"
    assert body["store"] is False
    assert "Up to $300 per night." in json.dumps(body["input"])


@pytest.mark.parametrize(
    "reply",
    [
        (200, anthropic_reply("", stop_reason="refusal")),
        (200, anthropic_reply('{"answerable": tr', stop_reason="max_tokens")),
        (401, {"type": "error", "error": {"type": "authentication_error", "message": "no"}}),
        (529, {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}),
    ],
)
def test_anthropic_failures_become_writer_errors(api, reply):
    api.reply = reply
    with pytest.raises(WriterError):
        anthropic_writer(api).write("Hotel limit?", SOURCES)


@pytest.mark.parametrize(
    "reply",
    [
        (200, openai_reply({"type": "refusal", "refusal": "No."})),
        (200, openai_reply(output_text('{"answerable": tr'), status="incomplete")),
        (401, {"error": {"message": "no", "type": "invalid_request_error"}}),
        (500, {"error": {"message": "busy", "type": "server_error"}}),
    ],
)
def test_openai_failures_become_writer_errors(api, reply):
    api.reply = reply
    with pytest.raises(WriterError):
        openai_writer(api).write("Hotel limit?", SOURCES)
