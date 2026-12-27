"""HTTP to the services the controller talks to: GitHub, AMP and AMP's Prometheus."""

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast

_LARGEST_ANSWER = 10 * 1024 * 1024


class ServiceError(Exception):
    """No useful answer. The same request may succeed later, unless `refused` says otherwise."""


class RefusedRequestError(ServiceError):
    """The service answered, with a status other than success."""

    def __init__(self, service: str, status: int, code: str, reason: str) -> None:
        super().__init__(f"{service} answered {status}: {reason}")
        self.status = status
        self.code = code


class AnswerTooLargeError(ServiceError):
    """The answer has more than the controller reads."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would take the token along to wherever it leads."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> None:
        return None


@dataclass(frozen=True)
class Service:
    name: str
    url: str
    # AMP is on this machine: a proxy could not reach it.
    through_proxy: bool = True
    # Seconds without a word, after which it counts as not reachable.
    timeout: float = 60.0

    def ask(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        file: Path | None = None,
        headers: Mapping[str, str] | None = None,
        largest: int = _LARGEST_ANSWER,
    ) -> bytes:
        """The body of a successful answer."""
        sent = {"User-Agent": "agent-microbox-factory", **(headers or {})}
        data = None if body is None else json.dumps(body).encode()
        if data is not None:
            sent["Content-Type"] = "application/json"
        if file is None:
            request = urllib.request.Request(self.url + path, data, sent, method=method)  # noqa: S310
            return self._send(request, largest)
        sent |= {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(file.stat().st_size),
        }
        with file.open("rb") as content:
            request = urllib.request.Request(self.url + path, content, sent, method=method)  # noqa: S310
            return self._send(request, largest)

    def ask_json(self, method: str, path: str, **options: Any) -> Any:
        answer = self.ask(method, path, **options)
        try:
            return json.loads(answer)
        except ValueError as error:
            raise ServiceError(f"{self.name} answered something that is not JSON") from error

    def _send(self, request: urllib.request.Request, largest: int) -> bytes:
        proxies = urllib.request.ProxyHandler(None if self.through_proxy else {})
        opener = urllib.request.build_opener(proxies, _NoRedirects)
        try:
            with opener.open(request, timeout=self.timeout) as answer:
                content = answer.read(largest + 1)
        except urllib.error.HTTPError as error:
            raise self._refusal(error) from error
        except (OSError, http.client.HTTPException) as error:
            reason = getattr(error, "reason", None) or error or type(error).__name__
            raise ServiceError(f"{self.name} cannot be reached: {reason}") from error
        if len(content) > largest:
            raise AnswerTooLargeError(f"{self.name} answered more than {largest} bytes")
        return content

    def _refusal(self, error: urllib.error.HTTPError) -> RefusedRequestError:
        """GitHub says why in `message`, AMP in `error` and `code`. Which right was missing, GitHub
        says in a header only."""
        try:
            answer: Any = json.loads(error.read(_LARGEST_ANSWER))
        except (OSError, http.client.HTTPException, ValueError):
            answer = None
        said = cast("dict[str, Any]", answer) if isinstance(answer, dict) else {}
        reason = str(said.get("error") or said.get("message") or error.reason)
        accepted = error.headers.get("X-Accepted-GitHub-Permissions")
        if error.code == 403 and accepted:
            reason += f" (it accepts {accepted})"
        return RefusedRequestError(self.name, error.code, str(said.get("code", "")), reason)
