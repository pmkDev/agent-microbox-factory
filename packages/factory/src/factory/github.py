"""What the controller does on GitHub, as a GitHub App (docs/adr/0004-github-app-and-its-key.md).

It reads issues and pull requests, posts comments and reviews that are comments, creates labels
and changes those of an issue. It makes commits on branches of its own, opens drafts of them and
marks these as ready for review. There is no code that approves or merges, or that takes a commit
away from a branch.
"""

import base64
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

import jwt

from factory.draft import CommitFiles, File
from factory.service import AnswerTooLargeError, RefusedRequestError, Service, ServiceError

_PAGE = 100
_RENEW_BEFORE_SECONDS = 300
# The least that each use needs, whatever more the App was installed with.
type _Right = tuple[tuple[str, str], ...]
_FETCH: _Right = (("contents", "read"),)
_RIGHTS: dict[str, _Right] = {
    "pull": (("pull_requests", "write"),),
    "issue": (("issues", "write"),),
}
# One pull request, its patch included, which is what its files say. In a public repository
# GitHub gives it to anyone.
_READ_PULL: _Right = (("contents", "read"), ("pull_requests", "read"))
_LINKED: _Right = (("issues", "read"), ("pull_requests", "read"))
_COMMIT: _Right = (("contents", "write"),)
# It names a branch, which only who may read the contents can see.
_OPEN: _Right = (("contents", "read"), ("pull_requests", "write"))
# GitHub asks for both, although no content changes (docs/github-app.md).
_READY: _Right = (("contents", "write"), ("pull_requests", "write"))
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
        "fields": "id createdAt lastEditedAt headRefOid headRefName baseRefName "
        "isCrossRepository isDraft author { __typename login }",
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

_CHANGES = """number title body createdAt author { __typename login }
          lastEditedAt editor { __typename login }
          renamed: timelineItems(last: 1, itemTypes: [RENAMED_TITLE_EVENT]) {
            nodes { ... on RenamedTitleEvent { createdAt actor { __typename login } } }
          }"""
_ISSUE = f"""query($owner: String!, $name: String!, $number: Int!) {{
  repository(owner: $owner, name: $name) {{
    item: issue(number: $number) {{
          {_CHANGES}
    }}
  }}
}}"""
_LINKED_ISSUES = f"""query($owner: String!, $name: String!, $number: Int!) {{
  repository(owner: $owner, name: $name) {{
    item: pullRequest(number: $number) {{
      body
      closingIssuesReferences(first: 5) {{
        nodes {{
          {_CHANGES}
          repository {{ nameWithOwner }}
        }}
      }}
    }}
  }}
}}"""
_MARK_READY = """mutation($id: ID!) {
  markPullRequestReadyForReview(input: {pullRequestId: $id}) {
    pullRequest { isDraft }
  }
}"""
# The branches that the factory opens its pull requests from.
OWN_BRANCHES = "factory/"
# What GraphQL calls an error about something that the token has no right to.
_HIDDEN = ("FORBIDDEN", "NOT_FOUND")
_RENOVATE = "renovate[bot]"


class KeyFileError(Exception):
    """The App's private key cannot be used."""


class OtherFilesError(Exception):
    """A commit would not hold what was proven. Says why, for people."""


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
    # A draft of this App (`_is_own_draft`).
    is_own_draft: bool = False
    by_renovate: bool = False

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
class OwnDraft:
    id: str
    # The App's account, such as `example-factory[bot]`.
    by: str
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
    state: str = "OPEN"
    # When its text, its title or the base of a pull request last changed.
    edited_at: str | None = None
    # A pull request's newest commit, the branch it goes to, and whether it comes from another
    # repository.
    commit: str = ""
    base: str = ""
    from_fork: bool = False
    # Set for a draft of this App (`_is_own_draft`).
    own_draft: OwnDraft | None = None


@dataclass(frozen=True)
class LinkedIssue:
    """What a pull request says it solves, or is to solve."""

    number: int
    title: str
    text: str
    # When it was opened, and its text and title last changed. Each with the person who did it, or
    # None for an app.
    changes: tuple[tuple[str, str | None], ...] = ()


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


@dataclass(frozen=True)
class PullState:
    """How it stands with a pull request of this App."""

    # GraphQL's.
    id: str
    is_open: bool
    is_merged: bool
    is_draft: bool


class GitHub:
    def __init__(self, api_url: str, app_id: str, key: str) -> None:
        self._service = Service("GitHub", api_url)
        # GitHub Enterprise Server has it at /api/graphql, next to /api/v3.
        self._graphql = Service("GitHub", api_url.removesuffix("/v3"))
        self._app_id = app_id
        self._key = key
        self._name: str | None = None
        self._tokens: dict[tuple[str, _Right], tuple[str, float]] = {}
        try:
            self._proof_of_identity()
        except (ValueError, TypeError, jwt.PyJWTError):
            # Without the cause: what it says about the key is nobody's business.
            raise KeyFileError("does not hold an RSA private key in PEM format") from None

    def open_items(self, kind: str, repository: str) -> list[Listed]:
        path = f"/repos/{repository}/{_LISTS[kind]}?state=open&"
        own = self._account()
        return [
            Listed(
                kind=kind,
                repository=repository,
                number=item["number"],
                labels=frozenset(label["name"].lower() for label in item["labels"]),
                is_own_draft=kind == "pull" and _is_own_draft_in_list(item, own),
                by_renovate=kind == "pull" and _app(item["user"], "type") == _RENOVATE,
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
        node = self._query(body, headers)["repository"]["item"]
        changed = [event["createdAt"] for event in node["changed"]["nodes"]]
        edited = [node["lastEditedAt"]] if node.get("lastEditedAt") else []
        own, own_draft = self._account(), None
        if item.kind == "pull" and _is_own_draft(
            is_draft=node["isDraft"],
            from_fork=node["isCrossRepository"],
            branch=node["headRefName"],
            # GraphQL leaves out the ending that REST has.
            by_app=_app(node["author"], "__typename") == own.removesuffix("[bot]"),
        ):
            own_draft = OwnDraft(node["id"], own, node["createdAt"])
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
            state=node["state"],
            edited_at=max(edited + changed, default=None),
            commit=node.get("headRefOid", ""),
            base=node.get("baseRefName", ""),
            from_fork=node.get("isCrossRepository", False),
            own_draft=own_draft,
        )

    def linked_issues(self, pull: Subject) -> list[LinkedIssue] | None:
        """The issues of the same repository that the pull request closes when it is merged. None
        when its text, which names them, is another one by now."""
        owner, name = pull.repository.split("/")
        body = {
            "query": _LINKED_ISSUES,
            "variables": {"owner": owner, "name": name, "number": pull.number},
        }
        headers = _headers(self._token(pull.repository, _LINKED))
        try:
            node = self._query(body, headers, partly=True)["repository"]["item"]
            text = node["body"]
            issues = [
                _linked(issue)
                for issue in node["closingIssuesReferences"]["nodes"]
                # GitHub leaves an issue empty that the token has no right to.
                if issue and issue["repository"]["nameWithOwner"].lower() == pull.repository.lower()
            ]
        except (KeyError, TypeError) as error:  # one of them is missing or null
            raise ServiceError(
                "GitHub does not say which issues the pull request closes"
            ) from error
        return issues if text == pull.text else None

    def issue(self, repository: str, number: int) -> LinkedIssue:
        """This issue as it is now."""
        owner, name = repository.split("/")
        body = {
            "query": _ISSUE,
            "variables": {"owner": owner, "name": name, "number": number},
        }
        headers = _headers(self._token(repository, _RIGHTS["issue"]))
        return _linked(self._query(body, headers)["repository"]["item"])

    def file(self, repository: str, name: str, branch: str) -> str | None:
        """This file on this branch, or None when there is none."""
        path = f"/repos/{repository}/contents/{name}?ref={quote(branch, safe='')}"
        accept = {"Accept": "application/vnd.github.raw+json"}
        try:
            return self._ask(repository, "GET", path, _FETCH, headers=accept).decode(
                errors="replace"
            )
        except RefusedRequestError as error:
            if error.status == 404:
                return None
            raise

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
        path, right = f"/repos/{repository}/pulls/{pull.number}", _READ_PULL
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
        path, right = f"/repos/{repository}/pulls/{number}", _READ_PULL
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

    # --- The draft of a fix ---------------------------------------------------------------------

    def branch(self, repository: str, name: str) -> tuple[str, str] | None:
        """The newest commit of this branch and the id of all its files, or None when there is no
        such branch."""
        try:
            found = self._ask_json(
                repository, "GET", f"/repos/{repository}/git/ref/heads/{name}", _FETCH
            )
        except RefusedRequestError as error:
            if error.status == 404:
                return None
            raise
        commit = found["object"]["sha"]
        path = f"/repos/{repository}/git/commits/{commit}"
        return commit, self._ask_json(repository, "GET", path, _FETCH)["tree"]["sha"]

    def commit(
        self, repository: str, parent: str, before: str, message: str, files: CommitFiles
    ) -> str:
        """A new commit on `parent`, whose files have the id `before`. No branch has it yet.

        It names no author: only then does GitHub sign it."""
        changes = [self._entry(repository, file) for file in files.files]
        tree = {"base_tree": before, "tree": changes}
        made = self._ask_json(
            repository, "POST", f"/repos/{repository}/git/trees", _COMMIT, body=tree
        )["sha"]
        if made != files.tree:
            raise OtherFilesError("GitHub made other files of the patches than those proven")
        commit = {"message": message, "tree": made, "parents": [parent]}
        return self._ask_json(
            repository, "POST", f"/repos/{repository}/git/commits", _COMMIT, body=commit
        )["sha"]

    def _entry(self, repository: str, file: File) -> dict[str, Any]:
        sha = None
        if file.content is not None:
            blob = {"content": base64.b64encode(file.content).decode(), "encoding": "base64"}
            sha = self._ask_json(
                repository, "POST", f"/repos/{repository}/git/blobs", _COMMIT, body=blob
            )["sha"]
        return {"path": file.path, "mode": file.mode, "type": "blob", "sha": sha}

    def create_branch(self, repository: str, name: str, commit: str) -> None:
        branch = {"ref": f"refs/heads/{name}", "sha": commit}
        self._ask_json(repository, "POST", f"/repos/{repository}/git/refs", _COMMIT, body=branch)

    def move_branch(self, repository: str, name: str, commit: str) -> None:
        """GitHub refuses it when the branch has a commit that this one does not build on."""
        path = f"/repos/{repository}/git/refs/heads/{name}"
        body = {"sha": commit, "force": False}
        self._ask_json(repository, "PATCH", path, _COMMIT, body=body)

    def pull_state(self, repository: str, number: int) -> PullState:
        path = f"/repos/{repository}/pulls/{number}"
        pull = self._ask_json(repository, "GET", path, _RIGHTS["pull"])
        return PullState(pull["node_id"], pull["state"] == "open", pull["merged"], pull["draft"])

    def own_reviews(self, repository: str, number: int, commit: str) -> list[str]:
        """What this App said in its reviews of this commit, the oldest first."""
        path = f"/repos/{repository}/pulls/{number}/reviews?"
        return [
            # Whoever edits it in a browser leaves other ends of lines.
            (review["body"] or "").replace("\r\n", "\n")
            for review in self._pages(repository, path, _RIGHTS["pull"])
            if review["commit_id"] == commit and self._is_by_app(review)
        ]

    def mark_ready(self, repository: str, pull_id: str) -> None:
        """Ends that this pull request is a draft. Only GraphQL can."""
        body = {"query": _MARK_READY, "variables": {"id": pull_id}}
        headers = _headers(self._token(repository, _READY))
        answer = self._graphql.ask_json("POST", "/graphql", body=body, headers=headers)
        errors: list[dict[str, Any]] = answer.get("errors") or []
        for error in errors:
            message = str(error.get("message"))
            if error.get("type") in (*_HIDDEN, "UNPROCESSABLE"):  # it is the same the next time
                raise RefusedRequestError("GitHub", 403, str(error["type"]), message)
            raise ServiceError(f"GitHub answered: {message}")

    def own_pull(self, repository: str, branch: str) -> int | None:
        """The pull request that this App opened from this branch, open or not."""
        head = quote(f"{repository.split('/')[0]}:{branch}", safe="")
        path = f"/repos/{repository}/pulls?state=all&head={head}&"
        pulls = self._pages(repository, path, _RIGHTS["pull"])
        return next((pull["number"] for pull in pulls if self._is_by_app(pull)), None)

    def open_draft(self, repository: str, branch: str, title: str, text: str) -> int:
        """Of this branch into the default one. Its number."""
        base = self._ask_json(repository, "GET", f"/repos/{repository}", _FETCH)["default_branch"]
        pull = {"title": title, "head": branch, "base": base, "body": text, "draft": True}
        return self._ask_json(repository, "POST", f"/repos/{repository}/pulls", _OPEN, body=pull)[
            "number"
        ]

    # --------------------------------------------------------------------------------------------

    def _query(
        self, body: dict[str, Any], headers: Mapping[str, str], *, partly: bool = False
    ) -> Any:
        """The data. With `partly`, also when GitHub hides a linked issue from this App."""
        answer = self._graphql.ask_json("POST", "/graphql", body=body, headers=headers)
        errors: list[dict[str, Any]] = answer.get("errors") or []
        for error in errors:
            if not (partly and _is_hidden_issue(error)):
                raise ServiceError(f"GitHub answered: {error.get('message')}")
        return answer["data"]

    def _account(self) -> str:
        """The login of this App's account, as REST has it."""
        if self._name is None:
            app = self._service.ask_json("GET", "/app", headers=self._as_app())
            self._name = f"{app['slug']}[bot]"
        return self._name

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
        return said["user"] is not None and said["user"]["login"] == self._account()

    def fetch_token(self, repository: str) -> str:
        """A token that can read the files of this repository and nothing else."""
        return self._token(repository, _FETCH)

    def _token(self, repository: str, right: _Right) -> str:
        """A token with these rights in one repository, valid for five minutes at least."""
        token, expires = self._tokens.get((repository, right), ("", 0.0))
        if expires - time.time() > _RENEW_BEFORE_SECONDS:
            return token
        installation = self._service.ask_json(
            "GET", f"/repos/{repository}/installation", headers=self._as_app()
        )
        answer = self._service.ask_json(
            "POST",
            f"/app/installations/{installation['id']}/access_tokens",
            body={"repositories": [repository.split("/")[1]], "permissions": dict(right)},
            headers=self._as_app(),
        )
        expires = datetime.fromisoformat(answer["expires_at"]).timestamp()
        self._tokens[repository, right] = (answer["token"], expires)
        return answer["token"]

    def _pages(self, repository: str, path: str, right: _Right) -> Iterator[dict[str, Any]]:
        number = 1
        while True:
            page = self._ask_json(repository, "GET", f"{path}per_page={_PAGE}&page={number}", right)
            yield from page
            if len(page) < _PAGE:
                return
            number += 1

    def _ask_json(
        self, repository: str, method: str, path: str, right: _Right, *, body: Any = None
    ) -> Any:
        headers = _headers(self._token(repository, right))
        return self._service.ask_json(method, path, body=body, headers=headers)

    def _ask(
        self,
        repository: str,
        method: str,
        path: str,
        right: _Right,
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


def _app(account: dict[str, Any] | None, kind: str) -> str | None:
    return account["login"] if account and account[kind] == "Bot" else None


def _is_hidden_issue(error: dict[str, Any]) -> bool:
    """A whole linked issue is hidden. A hidden part of one could be that a stranger edited it."""
    path: list[str | int] = error.get("path") or []
    return error.get("type") in _HIDDEN and path[-3:-1] == ["closingIssuesReferences", "nodes"]


def _is_own_draft(*, is_draft: bool, from_fork: bool, branch: str, by_app: bool) -> bool:
    """A draft that this App opened from a branch of its own in the repository itself.

    Nobody else can open one: GitHub names the author, and tells an app from a person.
    """
    return is_draft and by_app and not from_fork and branch.startswith(OWN_BRANCHES)


def _is_own_draft_in_list(pull: dict[str, Any], own: str) -> bool:
    head, base = pull["head"], pull["base"]
    return _is_own_draft(
        is_draft=pull["draft"],
        # Without a repository, the one it came from is gone.
        from_fork=head["repo"] is None or head["repo"]["full_name"] != base["repo"]["full_name"],
        branch=head["ref"],
        by_app=_app(pull["user"], "type") == own,
    )


def _linked(issue: dict[str, Any]) -> LinkedIssue:
    return LinkedIssue(issue["number"], issue["title"], issue["body"], _changes(issue))


def _changes(issue: dict[str, Any]) -> tuple[tuple[str, str | None], ...]:
    changes = [
        (e["createdAt"], _person(e["actor"], "__typename")) for e in issue["renamed"]["nodes"]
    ]
    changes.append((issue["createdAt"], _person(issue["author"], "__typename")))
    if issue["lastEditedAt"]:
        changes.append((issue["lastEditedAt"], _person(issue["editor"], "__typename")))
    return tuple(changes)


def _account(account: dict[str, Any] | None) -> Account:
    # GitHub shows an account that is gone as this one, and leaves it out here.
    if account is None:
        return Account("ghost", is_person=True)
    return Account(account["login"], is_person=account["type"] == "User")
