"""What the controller does on GitHub, as a GitHub App (docs/adr/0004-github-app-and-its-key.md).

It reads issues and pull requests, posts comments and reviews that are comments, creates labels
and changes those of an issue. There is no code that approves or merges.
"""

import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

import jwt

from factory.service import AnswerTooLargeError, RefusedRequestError, Service, ServiceError

_PAGE = 100
_RENEW_BEFORE_SECONDS = 300
# The least that each use needs, whatever more the App was installed with.
_FETCH = "contents", "read"
_RIGHTS = {"pull": ("pull_requests", "write"), "issue": ("issues", "write")}
_LISTS = {"pull": "pulls", "issue": "issues"}

_QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    item: %(item)s(number: $number) {
      %(fields)s
      title body state updatedAt
      labels(first: 100) { nodes { name } }
      labelled: timelineItems(last: 100, itemTypes: [LABELED_EVENT]) {
        nodes { ... on LabeledEvent { id createdAt actor { __typename login } label { name } } }
      }
      changed: timelineItems(last: 1, itemTypes: [%(changes)s]) {
        nodes { %(when_changed)s }
      }
    }
  }
}"""
# In one request, so that text, commit and label belong to the same moment. Only GraphQL tells when
# the text of an issue was edited, and that leaves out its title (docs/github-app.md).
_QUERIES = {
    "pull": _QUERY
    % {
        "item": "pullRequest",
        "fields": "headRefOid baseRefName isCrossRepository",
        "changes": "RENAMED_TITLE_EVENT, BASE_REF_CHANGED_EVENT",
        "when_changed": "... on RenamedTitleEvent { createdAt } "
        "... on BaseRefChangedEvent { createdAt }",
    },
    "issue": _QUERY
    % {
        "item": "issue",
        "fields": "lastEditedAt",
        "changes": "RENAMED_TITLE_EVENT",
        "when_changed": "... on RenamedTitleEvent { createdAt }",
    },
}


class KeyFileError(Exception):
    """The App's private key cannot be used."""


class TooLargeError(Exception):
    """GitHub does not give out the patch of a pull request because of its size."""


@dataclass(frozen=True)
class Listed:
    """An open issue or pull request in GitHub's list."""

    # `pull` or `issue`.
    kind: str
    repository: str
    number: int
    labels: frozenset[str]

    def __str__(self) -> str:
        return f"{self.repository}#{self.number}"


@dataclass(frozen=True)
class Labelled:
    """Somebody set a label."""

    id: str
    label: str
    # The login of a person, or None: an app can have the name of a person.
    by: str | None
    at: str


@dataclass(frozen=True)
class Subject:
    """An issue or a pull request as it was at one moment. Times are GitHub's, in whole seconds."""

    kind: str
    repository: str
    number: int
    title: str
    text: str
    labels: frozenset[str]
    # The last 100, in their order.
    labelled: tuple[Labelled, ...]
    updated_at: str
    # When the text or title of an issue, or the title or base of a pull request, last changed.
    edited_at: str | None = None
    # A pull request's newest commit, the branch it goes to, and whether it comes from another
    # repository.
    commit: str = ""
    base: str = ""
    from_fork: bool = False


@dataclass(frozen=True)
class Comment:
    # As for a label: None for an app.
    by: str | None
    text: str


@dataclass(frozen=True)
class Account:
    name: str
    # An app can have the name of a person.
    is_person: bool


@dataclass(frozen=True)
class Merge:
    by: Account
    at: str
    # The commit on the base branch, and the newest one of the pull request.
    commit: str
    head: str


@dataclass(frozen=True)
class Review:
    by: Account
    at: str
    commit: str | None
    # `approved`, `changes_requested`, `commented` or `dismissed`.
    verdict: str


@dataclass(frozen=True)
class Ended:
    """A pull request that is closed, with the reviews of everybody but this App."""

    closed_at: str
    merge: Merge | None
    reviews: tuple[Review, ...]


class GitHub:
    def __init__(self, api_url: str, app_id: str, key: str) -> None:
        self._service = Service("GitHub", api_url)
        # GitHub Enterprise Server has it at /api/graphql, next to /api/v3.
        self._graphql = Service("GitHub", api_url.removesuffix("/v3"))
        self._app_id = app_id
        self._key = key
        self._name: str | None = None
        self._tokens: dict[tuple[str, tuple[str, str]], tuple[str, float]] = {}
        try:
            self._proof_of_identity()
        except (ValueError, TypeError, jwt.PyJWTError):
            # Without the cause: what it says about the key is nobody's business.
            raise KeyFileError("does not hold an RSA private key in PEM format") from None

    def open_items(self, kind: str, repository: str) -> list[Listed]:
        path = f"/repos/{repository}/{_LISTS[kind]}?state=open&"
        return [
            Listed(
                kind=kind,
                repository=repository,
                number=item["number"],
                labels=frozenset(label["name"].lower() for label in item["labels"]),
            )
            for item in self._pages(repository, path, _RIGHTS[kind])
            # GitHub lists the pull requests among the issues as well.
            if kind == "pull" or "pull_request" not in item
        ]

    def subject(self, item: Listed) -> Subject:
        owner, name = item.repository.split("/")
        body = {
            "query": _QUERIES[item.kind],
            "variables": {"owner": owner, "name": name, "number": item.number},
        }
        headers = _headers(self._token(item.repository, _RIGHTS[item.kind]))
        answer = self._graphql.ask_json("POST", "/graphql", body=body, headers=headers)
        if answer.get("errors"):
            raise ServiceError(f"GitHub answered: {answer['errors'][0].get('message')}")
        node = answer["data"]["repository"]["item"]
        changed = [event["createdAt"] for event in node["changed"]["nodes"]]
        edited = [node["lastEditedAt"]] if node.get("lastEditedAt") else []
        return Subject(
            kind=item.kind,
            repository=item.repository,
            number=item.number,
            title=node["title"],
            text=node["body"],
            # One that was closed since GitHub's list was read has nothing to start.
            labels=frozenset(
                label["name"].lower()
                for label in node["labels"]["nodes"]
                if node["state"] == "OPEN"
            ),
            labelled=tuple(
                Labelled(
                    id=event["id"],
                    label=event["label"]["name"].lower(),
                    by=_person(event["actor"], "__typename"),
                    at=event["createdAt"],
                )
                for event in node["labelled"]["nodes"]
            ),
            updated_at=node["updatedAt"],
            edited_at=max(edited + changed, default=None),
            commit=node.get("headRefOid", ""),
            base=node.get("baseRefName", ""),
            from_fork=node.get("isCrossRepository", False),
        )

    def may_write(self, item: Listed, login: str) -> bool:
        """Whether this account has the right to write to the repository of this item."""
        path = f"/repos/{item.repository}/collaborators/{quote(login, safe='')}/permission"
        try:
            answer = self._ask_json(item.repository, "GET", path, _RIGHTS[item.kind])
        except RefusedRequestError as error:
            if error.status == 404:
                return False
            raise
        # GitHub answers `write` for the role maintain, and `read` for triage.
        return answer["permission"] in ("admin", "write")

    def comments(self, kind: str, repository: str, number: int) -> list[Comment]:
        path = f"/repos/{repository}/issues/{number}/comments?"
        return [
            Comment(by=_person(comment["user"], "type"), text=comment["body"] or "")
            for comment in self._pages(repository, path, _RIGHTS[kind])
        ]

    def newest_commit(self, repository: str) -> str:
        """Of the default branch."""
        return self._ask_json(repository, "GET", f"/repos/{repository}/commits/HEAD", _FETCH)["sha"]

    def patch(self, pull: Subject) -> str | None:
        """What the pull request changes, or None when it has another commit or base by now."""
        repository = pull.repository
        path, right = f"/repos/{repository}/pulls/{pull.number}", _RIGHTS["pull"]
        accept = {"Accept": "application/vnd.github.diff"}
        try:
            patch = self._ask(repository, "GET", path, right, headers=accept)
        except AnswerTooLargeError as error:
            raise TooLargeError(str(error)) from error
        except RefusedRequestError as error:
            if error.status == 406:
                raise TooLargeError(str(error)) from error
            raise
        # GitHub gives the patch of whatever is the newest commit and the base now.
        now = self._ask_json(repository, "GET", path, right)
        is_same = (now["head"]["sha"], now["base"]["ref"]) == (pull.commit, pull.base)
        return patch.decode(errors="replace") if is_same else None

    def ended(self, repository: str, number: int) -> Ended | None:
        """What became of a pull request, or None while it is open."""
        path, right = f"/repos/{repository}/pulls/{number}", _RIGHTS["pull"]
        pull = self._ask_json(repository, "GET", path, right)
        if pull["state"] == "open":
            return None
        merge = None
        if pull["merged"]:
            merge = Merge(
                by=_account(pull["merged_by"]),
                at=pull["merged_at"],
                commit=pull["merge_commit_sha"],
                head=pull["head"]["sha"],
            )
        reviews = tuple(
            Review(
                by=_account(review["user"]),
                at=review["submitted_at"],
                commit=review["commit_id"],
                verdict=review["state"].lower(),
            )
            for review in self._pages(repository, f"{path}/reviews?", right)
            if not self._is_by_app(review)
        )
        return Ended(pull["closed_at"], merge, reviews)

    def has_reviewed(self, repository: str, number: int, commit: str, mark: str) -> bool:
        """Whether this App has posted a review of this commit that begins with this mark."""
        path = f"/repos/{repository}/pulls/{number}/reviews?"
        return any(
            review["commit_id"] == commit and self._is_own(review, mark)
            for review in self._pages(repository, path, _RIGHTS["pull"])
        )

    def post_review(self, repository: str, number: int, commit: str, text: str) -> None:
        """Posts a review of this commit that neither approves nor asks for changes."""
        review = {"commit_id": commit, "event": "COMMENT", "body": text}
        path = f"/repos/{repository}/pulls/{number}/reviews"
        self._ask(repository, "POST", path, _RIGHTS["pull"], body=review)

    def has_commented(self, kind: str, repository: str, number: int, mark: str) -> bool:
        path = f"/repos/{repository}/issues/{number}/comments?"
        comments = self._pages(repository, path, _RIGHTS[kind])
        return any(self._is_own(comment, mark) for comment in comments)

    def post_comment(self, kind: str, repository: str, number: int, text: str) -> None:
        path = f"/repos/{repository}/issues/{number}/comments"
        self._ask(repository, "POST", path, _RIGHTS[kind], body={"body": text})

    def labels(self, repository: str) -> set[str]:
        """In lower case: GitHub does not tell it from upper case."""
        path = f"/repos/{repository}/labels?"
        return {label["name"].lower() for label in self._pages(repository, path, _RIGHTS["issue"])}

    def create_label(self, repository: str, name: str, color: str, description: str) -> None:
        label = {"name": name, "color": color, "description": description}
        self._ask(repository, "POST", f"/repos/{repository}/labels", _RIGHTS["issue"], body=label)

    def labels_of(self, repository: str, number: int) -> set[str]:
        """The labels of this issue, in lower case."""
        path = f"/repos/{repository}/issues/{number}/labels?"
        return {label["name"].lower() for label in self._pages(repository, path, _RIGHTS["issue"])}

    def add_label(self, repository: str, number: int, name: str) -> None:
        path = f"/repos/{repository}/issues/{number}/labels"
        self._ask(repository, "POST", path, _RIGHTS["issue"], body={"labels": [name]})

    def remove_label(self, repository: str, number: int, name: str) -> None:
        path = f"/repos/{repository}/issues/{number}/labels/{quote(name, safe='')}"
        try:
            self._ask(repository, "DELETE", path, _RIGHTS["issue"])
        except RefusedRequestError as error:
            if error.status != 404:  # somebody was faster
                raise

    def _is_own(self, said: dict[str, Any], mark: str) -> bool:
        return self._is_by_app(said) and (said["body"] or "").startswith(mark)

    def _is_by_app(self, said: dict[str, Any]) -> bool:
        if self._name is None:
            app = self._service.ask_json("GET", "/app", headers=self._as_app())
            self._name = f"{app['slug']}[bot]"
        return said["user"] is not None and said["user"]["login"] == self._name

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

    def _pages(
        self, repository: str, path: str, right: tuple[str, str]
    ) -> Iterator[dict[str, Any]]:
        number = 1
        while True:
            page = self._ask_json(repository, "GET", f"{path}per_page={_PAGE}&page={number}", right)
            yield from page
            if len(page) < _PAGE:
                return
            number += 1

    def _ask_json(self, repository: str, method: str, path: str, right: tuple[str, str]) -> Any:
        headers = _headers(self._token(repository, right))
        return self._service.ask_json(method, path, headers=headers)

    def _ask(
        self,
        repository: str,
        method: str,
        path: str,
        right: tuple[str, str],
        *,
        body: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> bytes:
        sent = {**_headers(self._token(repository, right)), **(headers or {})}
        return self._service.ask(method, path, body=body, headers=sent)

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


def _person(account: dict[str, Any] | None, kind: str) -> str | None:
    return account["login"] if account and account[kind] == "User" else None


def _account(account: dict[str, Any] | None) -> Account:
    # GitHub shows an account that is gone as this one, and leaves it out here.
    if account is None:
        return Account("ghost", is_person=True)
    return Account(account["login"], is_person=account["type"] == "User")
