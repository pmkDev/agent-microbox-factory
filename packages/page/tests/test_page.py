"""The page's server and its door, as programs, between a browser and the controller's interface.

What the page looks like in a browser, and that its container has no network, is tested in
`packages/factory/tests/t2_container.py`.
"""

import http.client
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingUnixStreamServer
from typing import Any

import pytest

STATIC = Path(__file__).parents[1] / "src/factory_page/static"


@dataclass
class Controller:
    """An interface that answers everything, and remembers what it was asked."""

    path: Path
    asked: list[str] = field(default_factory=list[str])

    def __post_init__(self) -> None:
        asked = self.asked

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                asked.append(f"{self.command} {self.path}")
                content = b'{"title": "<script>alert(1)</script>"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingUnixStreamServer(str(self.path), Handler)
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self.path.unlink()


@pytest.fixture
def controller(tmp_path: Path) -> Iterator[Controller]:
    fake = Controller(tmp_path / "controller.sock")
    yield fake
    if fake.path.exists():
        fake.close()


@pytest.fixture
def port(controller: Controller, tmp_path: Path) -> Iterator[int]:
    """Of the door, behind which the page is."""
    with socket.create_server(("127.0.0.1", 0)) as free:
        number: int = free.getsockname()[1]
    program = [sys.executable, "-m", "factory_page"]
    page = tmp_path / "page.sock"
    commands = (
        ["page", "--interface", str(controller.path), "--socket", str(page)],
        ["door", "--socket", str(page), "--port", str(number)],
    )
    running = [subprocess.Popen([*program, *command]) for command in commands]
    try:
        end = time.monotonic() + 30
        while True:
            try:
                assert ask(number, "/")[0] == 200
                break
            except (OSError, http.client.HTTPException):
                assert time.monotonic() < end, "the page does not answer"
                time.sleep(0.05)
        yield number
    finally:
        for one in running:
            one.terminate()
        assert [one.wait(timeout=30) for one in running] == [0, 0]


def ask(
    port: int, target: str, method: str = "GET", host: str | None = None
) -> tuple[int, http.client.HTTPMessage, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request(method, target, headers={"Host": host} if host else {})
        answer = connection.getresponse()
        return answer.status, answer.headers, answer.read()
    finally:
        connection.close()


def test_it_serves_its_files_and_lets_the_browser_load_nothing_else(port: int) -> None:
    for target, name in (("/", "index.html"), ("/page.css", "page.css"), ("/page.js", "page.js")):
        status, headers, content = ask(port, target)
        assert (status, content) == (200, (STATIC / name).read_bytes())
        policy = headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy
        assert "script-src 'self';" in policy
        assert "unsafe" not in policy
        assert "frame-ancestors 'none'" in policy
        assert "require-trusted-types-for 'script'" in policy
        assert headers["X-Content-Type-Options"] == "nosniff"
    text = "".join(file.read_text() for file in STATIC.iterdir())
    assert not re.findall(r"""(?:src|href|url)\s*[=(]\s*["']?(?:https?:)?//""", text)


def test_text_of_strangers_reaches_the_browser_as_json_only(
    port: int, controller: Controller
) -> None:
    for target in ("/v1/overview", "/v1/platform", "/v1/runs/20261227T100000Z-0a/log?from=7"):
        status, headers, content = ask(port, target)
        assert (status, headers["Content-Type"]) == (200, "application/json")
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert b"<script>" in content
        assert controller.asked[-1] == f"GET {target}"


@pytest.mark.parametrize(
    "target",
    [
        "/v1/kill",
        "/v1/runs",
        "/v1/runs/x/stop",
        "/v1/runs/x/log",
        "/v1/runs/x/log?from=1&more=1",
        "/v1/runs/../kill/log?from=1",
        "/v1/overview?x=1",
        "/v1/platform?query=up",
        "/v1/platform/api/v1/query",
        "/../page.js",
        "/static/page.js",
        "/etc/passwd",
        "http://127.0.0.1/v1/overview",
    ],
)
def test_it_asks_the_controller_for_nothing_else(
    target: str, port: int, controller: Controller
) -> None:
    assert ask(port, target)[0] == 404
    assert controller.asked == []


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def test_it_only_reads(method: str, port: int, controller: Controller) -> None:
    assert ask(port, "/v1/overview", method)[0] == 501
    assert controller.asked == []


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("localhost:8090", 200),
        ("127.0.0.1", 200),
        ("[::1]:8090", 403),
        ("attacker.example:8090", 403),
        ("127.0.0.1.attacker.example", 403),
        ("localhost@attacker.example", 403),
        ("[", 403),
    ],
)
def test_a_page_of_somebody_else_cannot_read_it(
    host: str, status: int, port: int, controller: Controller
) -> None:
    assert ask(port, "/v1/overview", host=host)[0] == status
    assert len(controller.asked) == (status == 200)


def test_it_stays_up_while_the_controller_is_down(port: int, controller: Controller) -> None:
    controller.close()
    status, _, content = ask(port, "/v1/overview")
    assert (status, content) == (502, b'{"error": "the controller does not answer"}')
    assert ask(port, "/")[0] == 200


def test_browsers_that_say_nothing_keep_nobody_out(port: int) -> None:
    silent = [socket.create_connection(("127.0.0.1", port)) for _ in range(30)]
    assert ask(port, "/")[0] == 200
    for one in silent:
        one.close()


# Runs in the program, on its main thread, just before it starts to answer.
ARRIVES = """
import ctypes, os, signal, socket, threading
listen = socket.socket.listen
def end():
    os.kill(os.getpid(), signal.{name})
class Dropped:
    def __del__(self):
        end()
def in_a_destructor():
    Dropped()
def while_the_main_thread_sleeps_on():
    threading.Timer(0.2, end).start()
    lock, take = ctypes.create_string_buffer(64), ctypes.CDLL(None).pthread_mutex_lock
    take(lock)
    take(lock)
def signal_and_listen(self, *backlog):
    {moment}()
    listen(self, *backlog)
socket.socket.listen = signal_and_listen
"""


# Python drops an exception that is raised in a destructor. And it runs a signal's handler on the
# main thread only, which sleeps on when the signal arrives just before it begins to wait. The lock
# stands for that: a signal does not wake who waits for it.
@pytest.mark.parametrize("moment", ["in_a_destructor", "while_the_main_thread_sleeps_on"])
@pytest.mark.parametrize("by", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.parametrize("program", ["page", "door"])
def test_a_signal_ends_both_programs_wherever_it_arrives(
    program: str, by: signal.Signals, moment: str, tmp_path: Path
) -> None:
    (tmp_path / "sitecustomize.py").write_text(ARRIVES.format(name=by.name, moment=moment))
    options = {"page": ["--interface", str(tmp_path / "controller.sock")], "door": ["--port", "0"]}
    command = [program, "--socket", str(tmp_path / "page.sock"), *options[program]]
    running = subprocess.Popen(
        [sys.executable, "-m", "factory_page", *command],
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
    )
    try:
        assert running.wait(timeout=10) == 0
    finally:
        running.kill()
        running.wait()
