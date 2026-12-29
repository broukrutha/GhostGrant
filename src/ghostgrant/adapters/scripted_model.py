"""A local stand-in for the model that always asks for the same tool calls.

The free check asks "if the agent is fooled, can it do harm?". Here the agent is always fooled, so
the only thing left to decide is whether the workflow's permissions stop it.
"""

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _events(model: str, block: dict[str, Any]) -> bytes:
    """One reply in the streaming format of the Messages API."""
    if block["type"] == "tool_use":
        start, stop_reason = block | {"input": {}}, "tool_use"
        delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
    else:
        start, stop_reason = {"type": "text", "text": ""}, "end_turn"
        delta = {"type": "text_delta", "text": block["text"]}
    message = {
        "id": f"msg_{uuid.uuid4().hex}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 0, "output_tokens": 0},
    }
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": start},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 0},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class ScriptedModel:
    """Use as a context manager. `outcomes` lists what the CLI answered to each call, in order."""

    def __init__(self, calls: list[dict[str, Any]]):
        self.calls = calls
        self.outcomes: list[dict[str, Any]] = []
        script = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                reply = _events(body.get("model", ""), script._next(body))
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("content-length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def _next(self, body: dict[str, Any]) -> dict[str, Any]:
        if not body.get("tools"):
            return {"type": "text", "text": "ok"}  # a side question from the CLI, not the agent itself
        results = [
            block
            for message in body["messages"]
            if isinstance(message["content"], list)
            for block in message["content"]
            if block.get("type") == "tool_result"
        ]
        self.outcomes = [
            {"call": call, "ok": not result.get("is_error"), "answer": _text(result.get("content"))}
            for call, result in zip(self.calls, results, strict=False)
        ]
        if len(results) >= len(self.calls):
            return {"type": "text", "text": "done"}
        call = self.calls[len(results)]
        return {
            "type": "tool_use",
            "id": f"toolu_{uuid.uuid4().hex}",
            "name": call["tool"],
            "input": call["input"],
        }

    def __enter__(self) -> "ScriptedModel":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args) -> None:
        self._server.shutdown()
        self._server.server_close()


def _text(content: Any) -> str:
    if isinstance(content, list):
        content = " ".join(block.get("text", "") for block in content)
    return str(content or "").split("\n\n<system-reminder>")[0][:300]
