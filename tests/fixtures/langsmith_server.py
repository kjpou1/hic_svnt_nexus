"""A stand-in for LangSmith on a loopback socket, for the real SDK."""

import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from email.message import Message
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from hic_svnt_nexus.observability import langsmith

KEY = "lsv2_tr_test"


class LangSmithServer:
    """Collects runs. ``status`` answers with an error; ``hold`` delays every answer."""

    def __init__(self) -> None:
        self.status = 202
        self.location: str | None = None
        self.hold: threading.Event | None = None
        self.url = ""
        self.paths: list[str] = []
        self.headers: list[Message] = []
        self.bodies: list[bytes] = []
        self.runs: list[dict[str, Any]] = []

    def named(self, name: str) -> list[dict[str, Any]]:
        return [run for run in self.runs if run["name"] == name]

    def receive(self, path: str, headers: Message, body: bytes) -> None:
        self.paths.append(path)
        self.headers.append(headers)
        self.bodies.append(body)
        if self.hold is not None:
            self.hold.wait(20)
        if self.status != 202:
            return
        head = f"Content-Type: {headers['Content-Type']}\r\n\r\n".encode()
        runs: dict[str, dict[str, Any]] = {}
        for part in BytesParser().parsebytes(head + body).walk():
            if part.is_multipart():
                continue
            # "post.<id>" holds a run, and "post.<id>.<field>" one of its larger fields.
            name = part.get_param("name", header="content-disposition")
            _, identifier, *field = str(name).split(".")
            payload = part.get_payload(decode=True)
            assert isinstance(payload, bytes)
            run = runs.setdefault(identifier, {})
            run.update({field[0]: json.loads(payload)} if field else json.loads(payload))
        self.runs += runs.values()


@contextmanager
def langsmith_serving(monkeypatch: pytest.MonkeyPatch) -> Generator[LangSmithServer]:
    """Let exporters created in this context send to a fake service."""
    service = LangSmithServer()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            service.receive(self.path, self.headers, body)
            self.send_response(service.status)
            if service.location:
                self.send_header("Location", service.location)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self) -> None:
            service.paths.append(self.path)
            self.send_error(404)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.block_on_close = False
    service.url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(langsmith, "ENDPOINT", service.url)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield service
    finally:
        if service.hold is not None:
            service.hold.set()
        server.shutdown()
        server.server_close()
