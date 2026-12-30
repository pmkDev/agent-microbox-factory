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
APP = {"login": BOT, "type": "Bot"}
PERSON = {"login": "maintainer", "type": "User"}


@dataclass
class Request:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class Item:
    """What an issue and a pull request have in common."""

    number: int
    title: str
    labels: list[str] = field(default_factory=list[str], kw_only=True)
    state: str = field(default="open", kw_only=True)
    text: str = field(default="The author's own reasoning.", kw_only=True)
    # GraphQL's nodes for who set a label and when, and the times of the other changes.
    labelled: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]], kw_only=True)
    # A new title, or another base of a pull request.
    changed_at: str | None = field(default=None, kw_only=True)
    edited_at: str | None = field(default=None, kw_only=True)
    opened_at: str = field(default="", kw_only=True)
    opened_by: str = field(default="helper", kw_only=True)
    # Who did the one or the other.
    changed_by: str = field(default="", kw_only=True)
    updated_at: str = field(default="", kw_only=True)
    comments: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]], kw_only=True)

    def said(self) -> list[str]:
        """What the App commented."""
        return [c["body"] for c in self.comments if c["user"]["login"] == BOT]


@dataclass
class Pull(Item):
    head: str
    base: str
    from_fork: bool = False
    # Who opened it, as REST has the account, and from which branch.
    author: dict[str, str] = field(default_factory=lambda: dict(PERSON))
    branch: str = "cheaper"
    draft: bool = False
    # The numbers of the issues that it closes.
    closes: list[int] = field(default_factory=list[int])
    # When and by whom it was merged, and the commit that came of it.
    merged: dict[str, Any] | None = None
    closed_at: str | None = None
    reviews: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


def git(folder: Path, *arguments: str, stdin: bytes | None = None, index: str = "") -> str:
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
        env={**os.environ, **config, **who, **({"GIT_INDEX_FILE": index} if index else {})},
    )
    return done.stdout.decode(errors="surrogateescape")


_LINKS = ("repository", "item", "closingIssuesReferences")


def _hide(answer: Any, path: list[str | int]) -> None:
    *parents, last = path
    for key in parents:
        answer = answer[key]
    answer[last] = None


class FakeGitHub:
    """One repository, `acme/shop`, in which one App is installed."""

    def __init__(self, folder: Path) -> None:
        self.requests: list[Request] = []
        self.tokens: dict[str, datetime] = {}
        self.rights: dict[str, dict[str, str]] = {}
        self.pulls: dict[int, Pull] = {}
        self.issues: dict[int, Item] = {}
        self.repository_labels: list[dict[str, str]] = [{"name": "Bug"}]
        # What GitHub answers for the right of an account. Everybody may read a public repository.
        self.permissions = {"maintainer": "admin", "colleague": "write", "helper": "read"}
        self._clock = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=30)
        self.token_lifetime = timedelta(hours=1)
        # A test puts in here what a request gets instead of an answer: a status, or None.
        self.trouble: Callable[[Request], int | None] = lambda _: None
        self.trouble_text = "Trouble"
        # What GitHub says would have been enough, when a right is missing.
        self.accepted_rights = ""
        # Where a redirect leads that a request with trouble is answered with.
        self.redirect_to = ""
        # The next review is accepted, but the controller never hears of it.
        self.lose_answer_to_review = False
        # The same for the next request whose path ends like this pattern.
        self.lose_answer_to = ""
        # What it makes of the files of a commit, instead of what it is told.
        self.other_tree = ""
        # What GraphQL hides below the issues that a pull request closes, as the path to it.
        self.hidden_path: list[str | int] | None = None
        # The type of the error with which it refuses to mark a draft as ready.
        self.refuses_ready = ""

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
        self.put("refs/heads/main", "main")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # --- What a test does on GitHub ---------------------------------------------------------

    def open_pull(
        self,
        files: dict[str, str],
        *labels: str,
        title: str = "Raise the price",
        from_fork: bool = False,
        **more: Any,
    ) -> Pull:
        """Opened with these labels, which the maintainer set."""
        number = len(self.pulls) + len(self.issues) + 1
        head = self._commit(f"pull-{number}", files)
        self.put(f"refs/pull/{number}/head", head)
        pull = Pull(number, title, head, self.main, from_fork, updated_at=self.now(), **more)
        pull.opened_at = pull.updated_at
        for name in labels:
            self.label(pull, name)
        self.pulls[number] = pull
        return pull

    def open_issue(self, *labels: str, title: str = "Wrong price", text: str = "It is 1.") -> Item:
        number = len(self.pulls) + len(self.issues) + 1
        issue = Item(number, title, text=text, updated_at=self.now(), opened_at=self.now())
        for name in labels:
            self.label(issue, name)
        self.issues[number] = issue
        return issue

    def push(self, pull: Pull, files: dict[str, str]) -> None:
        head = self._commit(f"pull-{pull.number}", files)
        self.put(f"refs/pull/{pull.number}/head", head)
        pull.head, pull.updated_at = head, self.now()

    def push_to_draft(self, pull: Pull, files: dict[str, str]) -> None:
        """Somebody with write access pushes to the branch of the App's draft."""
        git(self._work, "branch", f"pull-{pull.number}", pull.head)
        pull.head = self._commit(f"pull-{pull.number}", files)
        self.put(f"refs/heads/{pull.branch}", pull.head)

    def push_main(self, files: dict[str, str]) -> None:
        self.main = self._commit("main", files)
        self.put("refs/heads/main", "main")

    def label(self, item: Item, name: str, by: str = "maintainer", kind: str = "User") -> None:
        now = self.now()
        event = {
            "id": f"LE_{item.number}_{len(item.labelled)}",
            "createdAt": now,
            "actor": {"__typename": kind, "login": by},
            "label": {"name": name},
        }
        item.labelled.append(event)
        item.updated_at = now
        item.labels.append(name)

    def unlabel(self, item: Item, name: str) -> None:
        item.updated_at = self.now()
        item.labels.remove(name)

    def comment(self, item: Item, text: str, by: str, kind: str = "User") -> None:
        item.updated_at = self.now()
        item.comments.append({"body": text, "user": {"login": by, "type": kind}})

    def edit(
        self, item: Item, *, title: str | None = None, text: str | None = None, by: str = ""
    ) -> None:
        item.updated_at, item.changed_by = self.now(), by
        if title is not None:
            item.title, item.changed_at = title, item.updated_at
        if text is not None:
            item.text, item.edited_at = text, item.updated_at

    def retarget(self, pull: Pull, base: str) -> None:
        pull.updated_at = pull.changed_at = self.now()
        pull.base = base

    def review(self, pull: Pull, verdict: str, by: str, kind: str = "User") -> None:
        pull.updated_at = self.now()
        user = {"login": by, "type": kind}
        said = {"commit_id": pull.head, "body": "", "user": user, "state": verdict}
        pull.reviews.append({**said, "submitted_at": pull.updated_at})

    def review_by_app(self, pull: Pull, *must_fix: str, commit: str = "", by: str = BOT) -> None:
        """What a review factory says, without one."""
        shown = [f"**{n}. Must fix**\n\n```text\n{t}\n```" for n, t in enumerate(must_fix, 1)]
        found = "\n\n".join(shown or ["No findings."])
        body = f"<!-- a mark -->\n## Review by the factory\n\n{found}\n\nModel: one.\n"
        self.review(pull, "COMMENTED", by, "Bot" if by.endswith("[bot]") else "User")
        pull.reviews[-1] |= {"body": body, "commit_id": commit or pull.head}

    def merge(self, pull: Pull, by: str = "maintainer", kind: str = "User") -> str:
        """Somebody merges it, as a squash. The commit that comes of it."""
        self.close_pull(pull)
        commit = f"{pull.number:040x}"
        user = {"login": by, "type": kind}
        pull.merged = {"merged_at": pull.closed_at, "merged_by": user, "merge_commit_sha": commit}
        return commit

    def close_pull(self, pull: Pull) -> None:
        pull.state, pull.closed_at = "closed", self.now()

    def reopen(self, pull: Pull) -> None:
        pull.state, pull.closed_at, pull.updated_at = "open", None, self.now()

    def now(self) -> str:
        """GitHub's clock. It shows whole seconds, and here it goes on by one for each change."""
        self._clock += timedelta(seconds=1)
        return self._clock.strftime("%Y-%m-%dT%H:%M:%SZ")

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

    def put(self, ref: str, commit: str) -> None:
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
        rights = self.rights[credential]
        if route == "GET /repos/acme/shop":
            return 200, {"default_branch": "main"}
        if match := re.fullmatch(r"(GET|POST|PATCH) /repos/acme/shop/git/(\w+)(?:/(.+))?", route):
            if rights.get("contents") not in ("write", "read" if match[1] == "GET" else "write"):
                return 403, {"message": "Resource not accessible by integration"}
            return self._git_data(match, json.loads(request.body or b"{}"))
        if route == "GET /repos/acme/shop/commits/HEAD" and "contents" in rights:
            return 200, {"sha": self.main}
        if match := re.fullmatch(r"GET /repos/acme/shop/collaborators/([\w-]+)/permission", route):
            if match[1] == "nobody":
                return 404, {"message": "nobody is not a user"}
            return 200, {"permission": self.permissions.get(match[1], "read")}
        if match := re.fullmatch(r"GET /repos/acme/shop/contents/([\w.]+)", route):
            if "contents" not in rights:
                return 403, {"message": "Resource not accessible by integration"}
            assert request.headers["accept"] == "application/vnd.github.raw+json"
            (branch,) = parse_qs(url.query)["ref"]
            if match[1] not in git(self._work, "ls-tree", "--name-only", branch).split("\n"):
                return 404, {"message": "Not Found"}
            return 200, git(self._work, "show", f"{branch}:{match[1]}")
        if route == "POST /graphql":
            return self._graphql(json.loads(request.body), rights)
        if match := re.fullmatch(r"(GET|POST) /repos/acme/shop/issues/(\d+)/comments", route):
            number = int(match[2])
            item = self.pulls.get(number) or self.issues[number]
            if ("pull_requests" if number in self.pulls else "issues") not in rights:
                return 403, {"message": "Resource not accessible by integration"}
            if match[1] == "GET":
                return 200, _page(item.comments, url.query)
            self.comment(item, json.loads(request.body)["body"], BOT, "Bot")
            return 201, item.comments[-1]
        path = r"(GET|POST|DELETE) /repos/acme/shop/issues/(\d+)/labels(?:/([\w-]+))?"
        if "issues" in rights and (match := re.fullmatch(path, route)):
            return self._labels(match, request.body, url.query)
        if "issues" in rights:
            if route == "GET /repos/acme/shop/issues":
                open_ones = [i for i in [*self.pulls.values(), *self.issues.values()]]
                shown = [self._issue(i) for i in open_ones if i.state == "open"]
                return 200, _page(shown, url.query)
            if route == "GET /repos/acme/shop/labels":
                return 200, _page(self.repository_labels, url.query)
            if route == "POST /repos/acme/shop/labels":
                self.repository_labels.append(json.loads(request.body))
                return 201, self.repository_labels[-1]
        if "pull_requests" not in rights:
            return 403, {"message": "Resource not accessible by integration"}
        if route == "GET /repos/acme/shop/pulls":
            asked = parse_qs(url.query)
            shown = [
                self._pull(pull)
                for pull in self.pulls.values()
                if asked["state"] == ["all"] or pull.state == "open"
                if asked.get("head", [f"acme:{pull.branch}"]) == [f"acme:{pull.branch}"]
            ]
            return 200, _page(shown, url.query)
        if route == "POST /repos/acme/shop/pulls":
            return self._open(json.loads(request.body), rights)
        if match := re.fullmatch(r"(GET|POST) /repos/acme/shop/pulls/(\d+)(/reviews)?", route):
            pull = self.pulls[int(match[2])]
            if match[1] == "GET" and not match[3]:
                # Anyone may read it in a public repository. Here it is as in a private one.
                if "contents" not in rights:
                    return 403, {"message": "Resource not accessible by integration"}
                if request.headers["accept"] == "application/vnd.github.diff":
                    return 200, git(self._work, "diff", f"{pull.base}...{pull.head}")
                return 200, self._pull(pull)
            if match[1] == "GET":
                return 200, _page(pull.reviews, url.query)
            if match[3]:
                return self._review(pull, json.loads(request.body))
        return 404, {"message": "Not Found"}

    def branch(self, name: str) -> str | None:
        """Its newest commit."""
        target = str(self._root / "acme/shop.git")
        return git(self._work, "ls-remote", target, f"refs/heads/{name}").partition("\t")[0] or None

    def show(self, *arguments: str, stdin: bytes | None = None) -> str:
        """What git says about the commits here."""
        return git(self._work, *arguments, stdin=stdin)

    def _git_data(self, asked: re.Match[str], body: dict[str, Any]) -> tuple[int, Any]:
        """GitHub's interface to the objects of git."""
        method, what, name = asked.groups()
        if (method, what) == ("GET", "ref"):
            commit = self.branch(name.removeprefix("heads/"))
            return (200, {"object": {"sha": commit}}) if commit else (404, {"message": "Not Found"})
        if (method, what) == ("GET", "commits"):
            tree = git(self._work, "rev-parse", f"{name}^{{tree}}").strip()
            return 200, {"sha": name, "tree": {"sha": tree}}
        if (method, what) == ("PATCH", "refs"):
            return self._move_branch(name.removeprefix("heads/"), body)
        if what == "blobs":
            assert body["encoding"] == "base64"
            content = base64.b64decode(body["content"])
            sha = git(self._work, "hash-object", "-w", "--stdin", stdin=content).strip()
        elif what == "trees":
            index = str(self._work / ".git" / "index-of-the-interface")
            git(self._work, "read-tree", body["base_tree"], index=index)
            lines = [
                f"{file['mode'] if file['sha'] else 0} {file['sha'] or '0' * 40}\t{file['path']}\0"
                for file in body["tree"]
            ]
            added = "".join(lines).encode()
            git(self._work, "update-index", "-z", "--index-info", stdin=added, index=index)
            sha = self.other_tree or git(self._work, "write-tree", index=index).strip()
        elif what == "commits":
            parents = [part for parent in body["parents"] for part in ("-p", parent)]
            made = ["commit-tree", body["tree"], *parents, "-m", body["message"]]
            sha = git(self._work, *made).strip()
        else:
            assert what == "refs"
            sha = body["sha"]
            if self.branch(body["ref"].removeprefix("refs/heads/")):
                return 422, {"message": "Reference already exists"}
            self.put(body["ref"], sha)
        return 201, {"sha": sha}

    def _move_branch(self, name: str, body: dict[str, Any]) -> tuple[int, Any]:
        old = self.branch(name)
        assert old is not None
        if old not in git(self._work, "rev-list", body["sha"]).split():
            return 422, {"message": "Update is not a fast forward"}
        self.put(f"refs/heads/{name}", body["sha"])
        for pull in self.pulls.values():
            if pull.branch == name:
                pull.head, pull.updated_at = body["sha"], self.now()
        return 200, {"object": {"sha": body["sha"]}}

    def _mark_ready(self, name: str, rights: dict[str, str]) -> tuple[int, Any]:
        if self.refuses_ready or rights != {"contents": "write", "pull_requests": "write"}:
            kind = self.refuses_ready or "FORBIDDEN"
            message = "Resource not accessible by integration"
            return 200, {"data": None, "errors": [{"type": kind, "message": message}]}
        pull = self.pulls[int(name.removeprefix("PR_"))]
        pull.draft = False
        return 200, {"data": {"markPullRequestReadyForReview": {"pullRequest": {"isDraft": False}}}}

    def _open(self, asked: dict[str, Any], rights: dict[str, str]) -> tuple[int, Any]:
        """The App opens a pull request, which closes the issues that its text says."""
        head = self.branch(asked["head"])
        if rights != {"contents": "read", "pull_requests": "write"} or head is None:
            return 422, {"message": "Validation Failed"}
        number = len(self.pulls) + len(self.issues) + 1
        self.put(f"refs/pull/{number}/head", head)
        pull = Pull(
            number,
            asked["title"],
            head,
            asked["base"],
            author=dict(APP),
            branch=asked["head"],
            draft=asked["draft"],
            closes=[
                int(n)
                for n in re.findall(r"^(?:Fixes|Closes) #(\d+)$", asked["body"], re.MULTILINE)
            ],
            text=asked["body"],
            opened_at=self.now(),
        )
        pull.updated_at = pull.opened_at
        self.pulls[number] = pull
        return 201, {"number": number}

    def _labels(self, asked: re.Match[str], body: bytes, query: str) -> tuple[int, Any]:
        """The App's own events for its labels are left out: they release nothing."""
        method, number, name = asked.groups()
        item = self.issues[int(number)]
        if method == "GET":
            return 200, _page([{"name": name} for name in item.labels], query)
        item.updated_at = self.now()
        if method == "POST":
            item.labels += [n for n in json.loads(body)["labels"] if n not in item.labels]
        elif name in item.labels:
            item.labels.remove(name)
        else:
            return 404, {"message": "Label does not exist"}
        return 200, [{"name": name} for name in item.labels]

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
        assert wanted["permissions"] in (
            {"contents": "read"},
            {"contents": "write"},
            {"contents": "read", "pull_requests": "read"},
            {"contents": "read", "pull_requests": "write"},
            {"pull_requests": "write"},
            {"contents": "write", "pull_requests": "write"},
            {"issues": "write"},
            {"issues": "read", "pull_requests": "read"},
        )
        # What GitHub's tokens look like since October 2026.
        token = f"ghs_{APP_ID}_eyJkdW1teSI6.eyJkdW1teSI6.dummy-secret-{len(self.tokens):04}"
        self.rights[token] = wanted["permissions"]
        self.tokens[token] = datetime.now(UTC) + self.token_lifetime
        expires = self.tokens[token].strftime("%Y-%m-%dT%H:%M:%SZ")
        return 201, {"token": token, "expires_at": expires}

    def _graphql(self, asked: dict[str, Any], rights: dict[str, str]) -> tuple[int, Any]:
        """The one item that is asked for. It does not check the query's fields: GitHub would."""
        if asked["query"].startswith("mutation"):
            return self._mark_ready(asked["variables"]["id"], rights)
        assert asked["query"].startswith("query")
        given = asked["variables"]
        assert (given["owner"], given["name"]) == ("acme", "shop")
        is_pull = "pullRequest(" in asked["query"]
        item = (self.pulls if is_pull else self.issues).get(given["number"])
        if ("pull_requests" if is_pull else "issues") not in rights or item is None:
            return 200, {"data": None, "errors": [{"message": "Could not resolve"}]}
        if "closingIssuesReferences(" in asked["query"]:
            assert isinstance(item, Pull)
            linked = [self._linked(number, rights) for number in item.closes]
            found = _item({"body": item.text, "closingIssuesReferences": {"nodes": linked}})
            paths = [["nodes", i] for i, issue in enumerate(linked) if issue is None]
            if self.hidden_path is not None:
                paths.append(self.hidden_path)
                _hide(found, ["data", *_LINKS, *self.hidden_path])
            message = "Resource not accessible by integration"
            errors = [
                {"type": "FORBIDDEN", "path": [*_LINKS, *path], "message": message}
                for path in paths
            ]
            return 200, {**found, **({"errors": errors} if errors else {})}
        if "editor" in asked["query"]:
            return 200, _item(self._linked(item.number, rights) or {})
        node: dict[str, Any] = {
            "title": item.title,
            "body": item.text,
            "state": item.state.upper(),
            "updatedAt": item.updated_at,
            "lastEditedAt": item.edited_at,
            "labels": {"nodes": [{"name": name} for name in item.labels]},
            "labelled": {"nodes": item.labelled[-100:]},
            "changed": {"nodes": [{"createdAt": item.changed_at}] if item.changed_at else []},
        }
        if isinstance(item, Pull):
            node |= {
                "headRefOid": item.head,
                "baseRefName": item.base,
                "isCrossRepository": item.from_fork,
                "id": f"PR_{item.number}",
                "createdAt": item.opened_at,
                "headRefName": item.branch,
                "isDraft": item.draft,
                "author": {
                    "__typename": item.author["type"],
                    "login": item.author["login"].removesuffix("[bot]"),
                },
            }
        return 200, _item(node)

    def _linked(self, number: int, rights: dict[str, str]) -> dict[str, Any] | None:
        """An issue that a pull request closes. One of another repository has a negative number."""
        if "issues" not in rights or (number not in self.issues and number > 0):
            return None
        issue = self.issues[abs(number)]
        by = {"__typename": "User", "login": issue.changed_by}
        renamed = [{"createdAt": issue.changed_at, "actor": by}] if issue.changed_at else []
        name = "acme/shop" if number > 0 else "acme/other"
        shown = {"number": issue.number, "title": issue.title, "body": issue.text}
        return {
            **shown,
            "repository": {"nameWithOwner": name},
            "createdAt": issue.opened_at,
            "author": {"__typename": "User", "login": issue.opened_by},
            "lastEditedAt": issue.edited_at,
            "editor": by if issue.edited_at else None,
            "renamed": {"nodes": renamed},
        }

    def _issue(self, item: Item) -> dict[str, Any]:
        """GitHub lists pull requests among the issues, and says so."""
        mark: dict[str, Any] = {"pull_request": {}} if isinstance(item, Pull) else {}
        shown = {"number": item.number, "labels": [{"name": n} for n in item.labels]}
        return {**shown, "user": PERSON, **mark}

    def _pull(self, pull: Pull) -> dict[str, Any]:
        return {
            "number": pull.number,
            "node_id": f"PR_{pull.number}",
            "title": pull.title,
            "body": pull.text,
            "user": pull.author,
            "draft": pull.draft,
            "head": {
                "sha": pull.head,
                "ref": pull.branch,
                "repo": {"full_name": "stranger/shop" if pull.from_fork else "acme/shop"},
            },
            "base": {"sha": pull.base, "ref": pull.base, "repo": {"full_name": "acme/shop"}},
            "labels": [{"name": name} for name in pull.labels],
            "state": pull.state,
            "closed_at": pull.closed_at,
            "merged": pull.merged is not None,
            **(pull.merged or {"merged_at": None, "merged_by": None, "merge_commit_sha": "0" * 40}),
        }

    def _review(self, pull: Pull, review: dict[str, Any]) -> tuple[int, Any]:
        if review["commit_id"] != pull.head and review["commit_id"] not in git(
            self._work, "rev-list", pull.head
        ):
            return 422, {"message": "Unprocessable Entity"}
        if len(review["body"]) > 65536:
            return 422, {"message": "Body is too long"}
        said = {"user": {"login": BOT, "type": "Bot"}, "state": "COMMENTED"}
        pull.reviews.append({**review, **said, "submitted_at": self.now()})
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
                length = int(self.headers.get("content-length", 0))
                body = self.rfile.read(length)
                if len(body) < length:  # the controller was ended while it was sending
                    self.close_connection = True
                    return
                headers = {name.lower(): value for name, value in self.headers.items()}
                request = Request(self.command, self.path, headers, body)
                github.requests.append(request)
                trouble = github.trouble(request)
                if trouble is not None:
                    where = {"Location": github.redirect_to} if github.redirect_to else {}
                    if github.accepted_rights:
                        where["X-Accepted-GitHub-Permissions"] = github.accepted_rights
                    said = json.dumps({"message": github.trouble_text}).encode()
                    self._send(trouble, where, said)
                elif self.path.startswith("/api/"):
                    status, answer = github._answer(request)
                    posts_review = self.command == "POST" and self.path.endswith("/reviews")
                    if posts_review and status == 200 and github.lose_answer_to_review:
                        github.lose_answer_to_review = False
                        self.close_connection = True
                        return
                    lost = github.lose_answer_to
                    if lost and self.command != "GET" and re.search(f"{lost}$", self.path):
                        github.lose_answer_to = ""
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


def _item(node: dict[str, Any]) -> dict[str, Any]:
    return {"data": {"repository": {"item": node}}}


def _page[T](rows: list[T], query: str) -> list[T]:
    asked = parse_qs(query)
    size, page = int(asked["per_page"][0]), int(asked["page"][0])
    return rows[(page - 1) * size : page * size]


def basic(token: str) -> str:
    """How git presents an installation token to GitHub."""
    return "Basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()
