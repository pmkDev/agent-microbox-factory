"""Serves the page's files, and passes on what the controller's read-only interface answers.

What it gets from there is text of strangers: issues, agents and logs. It goes to the browser as
JSON only, and the page's script puts it into the document as text (`static/page.js`).
"""

import http.client
import re
import socket
import socketserver
from http.server import BaseHTTPRequestHandler
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/page.css": ("page.css", "text/css; charset=utf-8"),
    "/page.js": ("page.js", "text/javascript; charset=utf-8"),
}
# All that the page asks the controller for.
_PASSED_ON = re.compile(r"/v1/overview|/v1/platform|/v1/runs/[\w-]+/log\?from=[0-9]{1,9}", re.ASCII)
# A page of somebody else can have its own name lead to this machine. The browser then takes it for
# the same site, but still sends that name.
_HOSTS = ("127.0.0.1", "localhost")
_HEADERS = {
    # Nothing but the page's own files runs or loads, and text cannot become markup by mistake.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
        "require-trusted-types-for 'script'; trusted-types 'none'"
    ),
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}
# The controller waits up to a minute for each of two answers of AMP.
_CONTROLLER_SECONDS = 130.0
_BROWSER_SECONDS = 10.0


def serve(path: Path, interface: Path) -> None:
    """Answers at this socket until the program ends."""
    if path.is_socket():  # of a page that has ended
        path.unlink()
    with _Server(str(path), _handler(interface)) as server:
        # The door may have another user. Only these two have the folder.
        path.chmod(0o666)
        server.serve_forever()


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    # As many as the door lets in can wait to be taken.
    request_queue_size = 64

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A browser that hangs up is nothing to log."""


def _handler(interface: Path) -> type[BaseHTTPRequestHandler]:
    static = files("factory_page") / "static"
    contents = {path: ((static / name).read_bytes(), kind) for path, (name, kind) in _FILES.items()}

    class Handler(BaseHTTPRequestHandler):
        timeout = _BROWSER_SECONDS

        def do_GET(self) -> None:
            if not _is_local(self.headers.get("Host", "")):
                self._answer(403, b"This page is for this machine only.\n", "text/plain")
            elif self.path in contents:
                self._answer(200, *contents[self.path])
            elif _PASSED_ON.fullmatch(self.path):
                self._answer(*_ask(interface, self.path), "application/json")
            else:
                self._answer(404, b"There is no such page.\n", "text/plain")

        def _answer(self, status: int, content: bytes, kind: str) -> None:
            self.send_response(status)
            for name, value in _HEADERS.items():
                self.send_header(name, value)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: Any) -> None:
            """What somebody looks at is not logged."""

    return Handler


def _is_local(host: str) -> bool:
    try:
        return urlsplit(f"//{host}").hostname in _HOSTS
    except ValueError:
        return False


def _ask(interface: Path, target: str) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("controller", timeout=_CONTROLLER_SECONDS)
    try:
        connection.sock = socket.socket(socket.AF_UNIX)
        connection.sock.settimeout(_CONTROLLER_SECONDS)
        connection.sock.connect(str(interface))
        connection.request("GET", target)
        answer = connection.getresponse()
        return answer.status, answer.read()
    except (OSError, http.client.HTTPException):
        return 502, b'{"error": "the controller does not answer"}'
    finally:
        connection.close()
