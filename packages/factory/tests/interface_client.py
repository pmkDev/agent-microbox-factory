"""The controller's read-only interface, as the page asks it."""

import http.client
import json
import socket
from pathlib import Path
from typing import Any

type Json = dict[str, Any]


class Interface:
    """Asks at the socket, as the page does."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def ask(self, target: str, method: str = "GET") -> tuple[int, Any]:
        connection = http.client.HTTPConnection("controller", timeout=30)
        connection.sock = socket.socket(socket.AF_UNIX)
        connection.sock.connect(str(self.path))
        connection.request(method, target)
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        if answer.headers.get_content_type() == "application/json":
            return answer.status, json.loads(content)
        return answer.status, content

    def overview(self) -> Json:
        status, answer = self.ask("/v1/overview")
        assert status == 200, answer
        return answer

    def items(self) -> list[Json]:
        """Nothing while the controller does not listen yet."""
        if not self.path.exists():
            return []
        try:
            return self.overview()["workItems"]
        except ConnectionRefusedError:  # the socket is there a moment before it listens
            return []
