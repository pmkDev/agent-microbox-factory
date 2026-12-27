"""What the controller does on GitHub, as a GitHub App (docs/adr/0004-github-app-and-its-key.md).

It reads pull requests and posts reviews that are comments. There is no code that approves or
merges.
"""

import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import jwt

from factory.service import AnswerTooLargeError, RefusedRequestError, Service

_PAGE = 100
_RENEW_BEFORE_SECONDS = 300
# The least that each use needs, whatever more the App was installed with.
_REVIEW = "pull_requests", "write"
_FETCH = "contents", "read"


class KeyFileError(Exception):
    """The App's private key cannot be used."""


class TooLargeError(Exception):
    """GitHub does not give out the patch of a pull request because of its size."""


@dataclass(frozen=True)
class PullRequest:
    """A pull request at one commit. Equal to itself with another title or other labels."""

    repository: str
    number: int
    commit: str
    title: str = field(compare=False)
    labels: frozenset[str] = field(compare=False)

    def __str__(self) -> str:
        return f"{self.repository}#{self.number} at {self.commit[:10]}"


class GitHub:
    def __init__(self, api_url: str, app_id: str, key: str) -> None:
        self._service = Service("GitHub", api_url)
        self._app_id = app_id
        self._key = key
        self._name: str | None = None
        self._tokens: dict[tuple[str, tuple[str, str]], tuple[str, float]] = {}
        try:
            self._proof_of_identity()
        except (ValueError, TypeError, jwt.PyJWTError):
            # Without the cause: what it says about the key is nobody's business.
            raise KeyFileError("does not hold an RSA private key in PEM format") from None

    def open_pull_requests(self, repository: str) -> list[PullRequest]:
        return [
            PullRequest(
                repository=repository,
                number=pull["number"],
                commit=pull["head"]["sha"],
                title=pull["title"],
                labels=frozenset(label["name"].lower() for label in pull["labels"]),
            )
            for pull in self._pages(repository, f"/repos/{repository}/pulls?state=open&")
        ]

    def patch(self, pull: PullRequest) -> str | None:
        """What the pull request changes, or None when it has moved on to another commit."""
        path = f"/repos/{pull.repository}/pulls/{pull.number}"
        try:
            patch = self._ask(
                pull.repository, "GET", path, headers={"Accept": "application/vnd.github.diff"}
            )
        except AnswerTooLargeError as error:
            raise TooLargeError(str(error)) from error
        except RefusedRequestError as error:
            if error.status == 406:
                raise TooLargeError(str(error)) from error
            raise
        # GitHub gives the patch of whatever is the newest commit now.
        now = self._ask_json(pull.repository, "GET", path)
        return patch.decode(errors="replace") if now["head"]["sha"] == pull.commit else None

    def is_reviewed(self, pull: PullRequest) -> bool:
        """Whether this App has already posted a review of this commit."""
        if self._name is None:
            app = self._service.ask_json("GET", "/app", headers=self._as_app())
            self._name = f"{app['slug']}[bot]"
        path = f"/repos/{pull.repository}/pulls/{pull.number}/reviews?"
        return any(
            review["commit_id"] == pull.commit
            and review["user"] is not None
            and review["user"]["login"] == self._name
            for review in self._pages(pull.repository, path)
        )

    def post_review(self, pull: PullRequest, text: str) -> None:
        """Posts a review of this commit that neither approves nor asks for changes."""
        review = {"commit_id": pull.commit, "event": "COMMENT", "body": text}
        path = f"/repos/{pull.repository}/pulls/{pull.number}/reviews"
        self._ask(pull.repository, "POST", path, body=review)

    def fetch_token(self, repository: str) -> str:
        """A token that can read the files of this repository and nothing else."""
        return self._token(repository, _FETCH)

    def _token(self, repository: str, right: tuple[str, str]) -> str:
        """A token with one right in one repository, valid for five minutes at least."""
        token, expires = self._tokens.get((repository, right), ("", 0.0))
        if expires - time.time() > _RENEW_BEFORE_SECONDS:
            return token
        installation = self._service.ask_json(
            "GET", f"/repos/{repository}/installation", headers=self._as_app()
        )
        answer = self._service.ask_json(
            "POST",
            f"/app/installations/{installation['id']}/access_tokens",
            body={"repositories": [repository.split("/")[1]], "permissions": dict([right])},
            headers=self._as_app(),
        )
        expires = datetime.fromisoformat(answer["expires_at"]).timestamp()
        self._tokens[repository, right] = (answer["token"], expires)
        return answer["token"]

    def _pages(self, repository: str, path: str) -> Iterator[dict[str, Any]]:
        number = 1
        while True:
            page = self._ask_json(repository, "GET", f"{path}per_page={_PAGE}&page={number}")
            yield from page
            if len(page) < _PAGE:
                return
            number += 1

    def _ask_json(self, repository: str, method: str, path: str) -> Any:
        return self._service.ask_json(method, path, headers=self._as_installed(repository))

    def _ask(
        self,
        repository: str,
        method: str,
        path: str,
        *,
        body: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> bytes:
        sent = {**self._as_installed(repository), **(headers or {})}
        return self._service.ask(method, path, body=body, headers=sent)

    def _as_installed(self, repository: str) -> dict[str, str]:
        return _headers(self._token(repository, _REVIEW))

    def _as_app(self) -> dict[str, str]:
        return _headers(self._proof_of_identity())

    def _proof_of_identity(self) -> str:
        # A minute back for a clock that is ahead of GitHub's, which takes ten minutes at most.
        now = int(time.time())
        claims = {"iat": now - 60, "exp": now + 540, "iss": self._app_id}
        return jwt.encode(claims, self._key, algorithm="RS256")


def _headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
