"""Shared test fixtures and mock LLM client."""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest


if os.environ.get("TINY_CLAUDE_CODE_TEST_TARGET") == "ref":
    # Run the chapter tests against the reference implementation.
    sys.path.insert(0, str(Path(__file__).parent / "src"))
    sys.modules["tiny_claude_code"] = importlib.import_module("tiny_claude_code_ref")

    class _RefAliasLoader:
        """Reuse an already-imported ref module instead of executing it again."""

        def __init__(self, module: object) -> None:
            self.module = module

        def create_module(self, spec: object) -> object:
            return self.module

        def exec_module(self, module: object) -> None:
            pass

    class _RefAliasFinder:
        """Map ``tiny_claude_code.*`` imports onto ``tiny_claude_code_ref.*``.

        Without this, ``tiny_claude_code.workflow`` executes the ref file a
        second time, producing duplicate classes from the same source — so an
        ``except SomeError`` in ref code would not catch the aliased twin.
        """

        def find_spec(self, fullname: str, path=None, target=None):
            if not fullname.startswith("tiny_claude_code."):
                return None
            ref_name = "tiny_claude_code_ref" + fullname[len("tiny_claude_code"):]
            try:
                module = importlib.import_module(ref_name)
            except ModuleNotFoundError:
                return None
            return importlib.util.spec_from_loader(
                fullname,
                _RefAliasLoader(module),
                is_package=hasattr(module, "__path__"),
            )

    sys.meta_path.insert(0, _RefAliasFinder())


@dataclass
class MockTextBlock:
    """Mimics Anthropic TextBlock."""
    type: str = "text"
    text: str = ""


@dataclass
class MockToolUseBlock:
    """Mimics Anthropic ToolUseBlock."""
    type: str = "tool_use"
    id: str = "toolu_01"
    name: str = ""
    input: dict[str, Any] = field(default_factory=dict)


@dataclass
class MockMessage:
    """Mimics Anthropic Message."""
    content: list[Any] = field(default_factory=list)
    stop_reason: str = "end_turn"
    model: str = "mock-model"
    role: str = "assistant"


class MockLLMClient:
    """Programmable mock LLM client for testing.

    Usage:
        client = MockLLMClient()
        client.add_text_response("Hello!")
        client.add_tool_use_response("bash", {"command": "ls"})
        client.add_text_response("Here are the files...")
    """

    def __init__(self) -> None:
        self.responses: list[MockMessage] = []
        self._call_count = 0
        self.last_system: str | None = None

    def add_text_response(self, text: str) -> None:
        self.responses.append(MockMessage(
            content=[MockTextBlock(text=text)],
            stop_reason="end_turn",
        ))

    def add_tool_use_response(
        self,
        tool_name: str,
        tool_input: dict[str, Any] | None = None,
        stop_reason: str = "tool_use",
    ) -> None:
        self.responses.append(MockMessage(
            content=[MockToolUseBlock(name=tool_name, input=tool_input or {})],
            stop_reason=stop_reason,
        ))

    def add_mixed_response(
        self,
        text: str,
        tool_name: str,
        tool_input: dict[str, Any] | None = None,
    ) -> None:
        self.responses.append(MockMessage(
            content=[
                MockTextBlock(text=text),
                MockToolUseBlock(name=tool_name, input=tool_input or {}),
            ],
            stop_reason="tool_use",
        ))

    def add_tool_use_blocks_response(
        self,
        tool_calls: list[tuple[str, dict[str, Any]]],
        stop_reason: str = "tool_use",
    ) -> None:
        self.responses.append(MockMessage(
            content=[
                MockToolUseBlock(id=f"toolu_{index:02d}", name=name, input=tool_input)
                for index, (name, tool_input) in enumerate(tool_calls, 1)
            ],
            stop_reason=stop_reason,
        ))

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 8000,
        system: str | None = None,
    ) -> MockMessage:
        self.last_system = system
        if self._call_count >= len(self.responses):
            return MockMessage(
                content=[MockTextBlock(text="No more responses configured.")],
                stop_reason="end_turn",
            )
        response = self.responses[self._call_count]
        self._call_count += 1
        return response


@pytest.fixture
def mock_client() -> MockLLMClient:
    return MockLLMClient()


class FakeProvider:
    """A tiny chat-completions server so the HTTP paths are tested for real.

    ch20/ch21 exercise the wire format, but until now only through injected
    transports: the actual ``urllib`` request, the SSE line reader, and the
    socket-level error handling were never executed. Each scripted turn is one
    request:

    - a ``dict`` → JSON reply (non-streaming call)
    - a ``list`` of dicts → ``data:`` lines (streaming call)
    - ``("error", 429)`` → HTTP error with that status
    """

    def __init__(self, *turns: Any) -> None:
        if not turns:
            raise ValueError("FakeProvider needs at least one turn")
        self.turns = list(turns)
        self.requests: list[dict[str, Any]] = []
        self._index = 0
        self._server: HTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None, "provider is not running"
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self) -> "FakeProvider":
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args: Any) -> None:  # keep test output clean
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                payload = json.loads(raw.decode("utf-8") or "{}")
                provider.requests.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers.items()),
                        "payload": payload,
                    }
                )
                turn = provider._next_turn()
                if isinstance(turn, tuple) and turn[0] == "error":
                    body = b'{"error": "scripted failure"}'
                    self.send_response(turn[1])
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Retry-After", "1")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if payload.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for chunk in turn:
                        line = f"data: {json.dumps(chunk)}\n\n".encode("utf-8")
                        self.wfile.write(line)
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return
                body = json.dumps(turn).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        # A short poll interval keeps shutdown() from costing half a second per
        # server, which matters when a test file starts a dozen of them.
        self._thread = threading.Thread(
            target=lambda: self._server.serve_forever(poll_interval=0.01),
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _next_turn(self) -> Any:
        turn = self.turns[min(self._index, len(self.turns) - 1)]
        self._index += 1
        return turn


@pytest.fixture
def fake_provider():
    """Factory fixture: ``fake_provider(turn, ...)`` starts a fake server."""

    started: list[FakeProvider] = []

    def _start(*turns: Any) -> FakeProvider:
        provider = FakeProvider(*turns).__enter__()
        started.append(provider)
        return provider

    yield _start

    for provider in started:
        provider.__exit__(None, None, None)
