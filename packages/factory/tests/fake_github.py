"""A GitHub that knows only what the controller needs of it: its REST API and git, over HTTP.

It checks what GitHub would: the App's signature, the token, and the rights that it was asked for.
Everything it was sent is kept, so that a test can look for what must not be there.
"""

import base64
import json
import os
import re
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

APP_ID = "4711"
BOT = "example-factory[bot]"


@dataclass
class Request:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class Pull:
    number: int
    title: str
    head: str
    base: str
    labels: list[str]
    state: str = "open"
    reviews: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


def git(folder: Path, *arguments: str, stdin: bytes | None = None) -> str:
    who = {
        f"GIT_{role}_{part}": value
        for role in ("AUTHOR", "COMMITTER")
        for part, value in (("NAME", "Test"), ("EMAIL", "test@example.invalid"))
    }
    config = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(
        ["git", *arguments],  # noqa: S607
        cwd=folder,
        input=stdin,
        capture_output=True,
        check=True,
        env={**os.environ, **config, **who},
    )
    return done.stdout.decode()


class FakeGitHub:
    """One repository, `acme/shop`, in which one App is installed."""

    def __init__(self, folder: Path) -> None:
        self.requests: list[Request] = []
        self.tokens: dict[str, datetime] = {}
        self.rights: dict[str, dict[str, str]] = {}
        self.pulls: dict[int, Pull] = {}
        self.token_lifetime = timedelta(hours=1)
        # A test puts in here what a request gets instead of an answer: a status, or None.
        self.trouble: Callable[[Request], int | None] = lambda _: None
        self.trouble_text = "Trouble"
        # Where a redirect leads that a request with trouble is answered with.
        self.redirect_to = ""
        # The next review is accepted, but the controller never hears of it.
        self.lose_answer_to_review = False

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ).decode()
        self._public_key = key.public_key()

        self._work = folder / "work"
        self._root = folder / "git"
        (self._root / "acme").mkdir(parents=True)
        self._work.mkdir()
        git(self._root, "init", "--quiet", "--bare", "acme/shop.git")
        git(self._work, "init", "--quiet", "--initial-branch=main")
        (self._work / "price.py").write_text("def price() -> int:\n    return 1\n")
        git(self._work, "add", ".")
        git(self._work, "commit", "--quiet", "--message=Start")
        self.main = git(self._work, "rev-parse", "HEAD").strip()
        self._push("main", "refs/heads/main")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # --- What a test does on GitHub ---------------------------------------------------------

    def open_pull(
        self, files: dict[str, str], *labels: str, title: str = "Raise the price"
    ) -> Pull:
        number = len(self.pulls) + 1
        head = self._commit(f"pull-{number}", files)
        self.pulls[number] = Pull(number, title, head, self.main, list(labels))
        self._push(head, f"refs/pull/{number}/head")
        return self.pulls[number]

    def push(self, pull: Pull, files: dict[str, str]) -> None:
        pull.head = self._commit(f"pull-{pull.number}", files)
        self._push(pull.head, f"refs/pull/{pull.number}/head")

    def reviews(self) -> list[dict[str, Any]]:
        return [review for pull in self.pulls.values() for review in pull.reviews]

    def _commit(self, branch: str, files: dict[str, str]) -> str:
        known = git(self._work, "branch", "--list", branch).strip()
        git(self._work, "checkout", "--quiet", *([branch] if known else ["-b", branch, self.main]))
        for name, text in files.items():
            (self._work / name).parent.mkdir(parents=True, exist_ok=True)
            (self._work / name).write_text(text)
        git(self._work, "add", "--force", ".")
        git(self._work, "commit", "--quiet", "--message=Change")
        return git(self._work, "rev-parse", "HEAD").strip()

    def _push(self, commit: str, ref: str) -> None:
        target = str(self._root / "acme/shop.git")
        git(self._work, "push", "--quiet", "--force", target, f"{commit}:{ref}")

    # --- What GitHub answers ----------------------------------------------------------------

    def _answer(self, request: Request) -> tuple[int, Any]:
        url = urlsplit(request.path)
        route = f"{request.method} {url.path.removeprefix('/api')}"
        scheme, _, credential = request.headers.get("authorization", "").partition(" ")
        if scheme != "Bearer":
            return 401, {"message": "Requires authentication"}
        if route in ("GET /app", "GET /repos/acme/shop/installation"):
            return self._as_app(credential, {"slug": "example-factory", "id": 99})
        if route == "POST /app/installations/99/access_tokens":
            status, _ = self._as_app(credential, None)
            return self._token(json.loads(request.body)) if status == 200 else (401, {})

        if self.tokens.get(credential, datetime.min.replace(tzinfo=UTC)) < datetime.now(UTC):
            return 401, {"message": "Bad credentials"}
        if "pull_requests" not in self.rights[credential]:
            return 403, {"message": "Resource not accessible by integration"}
        if route == "GET /repos/acme/shop/pulls":
            query = parse_qs(url.query)
            size, page = int(query["per_page"][0]), int(query["page"][0])
            shown = [pull for pull in self.pulls.values() if pull.state == query["state"][0]]
            return 200, [self._pull(p) for p in shown[(page - 1) * size : page * size]]
        if match := re.fullmatch(r"(GET|POST) /repos/acme/shop/pulls/(\d+)(/reviews)?", route):
            pull = self.pulls[int(match[2])]
            if match[1] == "GET" and not match[3]:
                if request.headers["accept"] == "application/vnd.github.diff":
                    return 200, git(self._work, "diff", f"{pull.base}...{pull.head}")
                return 200, self._pull(pull)
            if match[1] == "GET":
                size = int(parse_qs(url.query)["per_page"][0])
                page = int(parse_qs(url.query)["page"][0])
                return 200, pull.reviews[(page - 1) * size : page * size]
            if match[3]:
                return self._review(pull, json.loads(request.body))
        return 404, {"message": "Not Found"}

    def _as_app(self, token: str, answer: Any) -> tuple[int, Any]:
        try:
            claims = jwt.decode(token, self._public_key, algorithms=["RS256"], issuer=APP_ID)
        except jwt.InvalidTokenError as error:
            return 401, {"message": f"A JSON web token could not be decoded: {error}"}
        if claims["exp"] - datetime.now(UTC).timestamp() > 600:
            return 401, {"message": "'Expiration time' claim ('exp') is too far in the future"}
        return 200, answer

    def _token(self, wanted: dict[str, Any]) -> tuple[int, Any]:
        assert wanted["repositories"] == ["shop"]
        assert wanted["permissions"] in ({"contents": "read"}, {"pull_requests": "write"})
        # What GitHub's tokens look like since October 2026.
        token = f"ghs_{APP_ID}_eyJkdW1teSI6.eyJkdW1teSI6.dummy-secret-{len(self.tokens):04}"
        self.rights[token] = wanted["permissions"]
        self.tokens[token] = datetime.now(UTC) + self.token_lifetime
        expires = self.tokens[token].strftime("%Y-%m-%dT%H:%M:%SZ")
        return 201, {"token": token, "expires_at": expires}

    def _pull(self, pull: Pull) -> dict[str, Any]:
        return {
            "number": pull.number,
            "title": pull.title,
            "body": "The author's own reasoning.",
            "head": {"sha": pull.head},
            "base": {"sha": pull.base},
            "labels": [{"name": name} for name in pull.labels],
        }

    def _review(self, pull: Pull, review: dict[str, Any]) -> tuple[int, Any]:
        if review["commit_id"] != pull.head and review["commit_id"] not in git(
            self._work, "rev-list", pull.head
        ):
            return 422, {"message": "Unprocessable Entity"}
        if len(review["body"]) > 65536:
            return 422, {"message": "Body is too long"}
        pull.reviews.append({**review, "user": {"login": BOT}, "state": "COMMENTED"})
        return 200, pull.reviews[-1]

    def _git(self, request: Request) -> tuple[int, dict[str, str], bytes]:
        url = urlsplit(request.path)
        environment = {
            **os.environ,
            "GIT_PROJECT_ROOT": str(self._root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "REQUEST_METHOD": request.method,
            "PATH_INFO": url.path,
            "QUERY_STRING": url.query,
            "CONTENT_TYPE": request.headers.get("content-type", ""),
            "HTTP_CONTENT_ENCODING": request.headers.get("content-encoding", ""),
            "HTTP_GIT_PROTOCOL": request.headers.get("git-protocol", ""),
        }
        done = subprocess.run(
            ["git", "http-backend"],  # noqa: S607
            input=request.body,
            capture_output=True,
            check=True,
            env=environment,
        )
        head, _, body = done.stdout.partition(b"\r\n\r\n")
        headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n"))
        return int(headers.pop("Status", "200").split()[0]), headers, body

    def _git_allowed(self, request: Request) -> bool:
        return any(
            request.headers.get("authorization") == basic(token) and "contents" in rights
            for token, rights in self.rights.items()
        )

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        github = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _serve(self) -> None:
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                headers = {name.lower(): value for name, value in self.headers.items()}
                request = Request(self.command, self.path, headers, body)
                github.requests.append(request)
                trouble = github.trouble(request)
                if trouble is not None:
                    where = {"Location": github.redirect_to} if github.redirect_to else {}
                    said = json.dumps({"message": github.trouble_text}).encode()
                    self._send(trouble, where, said)
                elif self.path.startswith("/api/"):
                    status, answer = github._answer(request)
                    if status == 200 and self.command == "POST" and github.lose_answer_to_review:
                        github.lose_answer_to_review = False
                        self.close_connection = True
                        return
                    text = answer if isinstance(answer, str) else json.dumps(answer)
                    self._send(status, {}, text.encode())
                elif github._git_allowed(request):
                    self._send(*github._git(request))
                else:
                    self._send(401, {"WWW-Authenticate": "Basic"}, b"")

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve

            def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler


def basic(token: str) -> str:
    """How git presents an installation token to GitHub."""
    return "Basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()
