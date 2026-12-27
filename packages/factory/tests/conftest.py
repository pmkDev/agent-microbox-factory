import json
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from controller_program import ControllerProgram
from factory.schema import violations
from fake_amp import FakeAmp
from fake_github import APP_ID, FakeGitHub

EXAMPLES = Path(__file__).parent / "examples"


@pytest.fixture
def github(tmp_path: Path) -> Iterator[FakeGitHub]:
    fake = FakeGitHub(tmp_path)
    yield fake
    fake.close()
    # In no scenario does the controller write anything but tokens, comments, labels and, for a
    # draft of its own, new commits on a branch of its own, and that the draft is ready. So nothing
    # is ever merged or approved.
    for request in fake.requests:
        if request.path.startswith("/api/") and request.method != "GET":
            if re.fullmatch(r"/api/repos/acme/shop/issues/\d+/labels(/[\w-]+)?", request.path):
                assert request.method in ("POST", "DELETE")
                continue
            if re.fullmatch(r"/api/repos/acme/shop/git/refs/heads/factory/.+", request.path):
                assert request.method == "PATCH"
                assert json.loads(request.body)["force"] is False
                continue
            assert request.method == "POST"
            if request.path == "/api/graphql":
                asked = json.loads(request.body)["query"]
                is_ready = asked.startswith(
                    "mutation($id: ID!) {\n  markPullRequestReadyForReview("
                )
                assert is_ready or asked.startswith("query")
                continue
            if re.fullmatch(r"/api/repos/acme/shop/(issues/\d+/comments|labels)", request.path):
                continue
            if re.fullmatch(r"/api/repos/acme/shop/git/(blobs|trees)", request.path):
                continue
            if request.path == "/api/repos/acme/shop/git/commits":
                # GitHub signs it only without an author and a committer.
                assert set(json.loads(request.body)) == {"message", "tree", "parents"}
            elif request.path == "/api/repos/acme/shop/git/refs":
                assert json.loads(request.body)["ref"].startswith("refs/heads/factory/")
            elif request.path == "/api/repos/acme/shop/pulls":
                assert json.loads(request.body)["draft"] is True
            elif re.fullmatch(r"/api/repos/acme/shop/pulls/\d+/reviews", request.path):
                assert json.loads(request.body)["event"] == "COMMENT"
            else:
                assert request.path == "/api/app/installations/99/access_tokens"
        assert "git-receive-pack" not in request.path


@pytest.fixture
def amp() -> Iterator[FakeAmp]:
    fake = FakeAmp()
    yield fake
    fake.close()


@pytest.fixture
def key_file(github: FakeGitHub, tmp_path: Path) -> Path:
    file = tmp_path / "app-key.pem"
    file.write_text(github.key)
    file.chmod(0o600)
    return file


@pytest.fixture
def state_dir(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "state"
    folder.mkdir()
    yield folder
    # In no scenario does an evidence record break its schema.
    for file in (folder / "records").glob("*.json"):
        assert list(violations(json.loads(file.read_text()), "record.schema.json")) == [], file


@pytest.fixture
def start(
    github: FakeGitHub, amp: FakeAmp, key_file: Path, state_dir: Path, tmp_path: Path
) -> Callable[..., ControllerProgram]:
    """Starts the controller between the two fakes, with the review example."""

    def start(
        directory: Path | tuple[Path, ...] = EXAMPLES / "review",
        *options: str,
        **environment: str,
    ) -> ControllerProgram:
        directories = directory if isinstance(directory, tuple) else (directory,)
        command = [sys.executable, "-m", "factory.cli", "run", *map(str, directories)]
        command += ["--app-id", APP_ID, "--key-file", str(key_file), "--poll-seconds", "0.1"]
        command += ["--github-api-url", f"{github.url}/api", "--github-url", github.url]
        command += ["--amp-url", amp.url, *options]
        command += ["--state-dir", str(state_dir)]
        scratch = tmp_path / "scratch"
        scratch.mkdir(exist_ok=True)
        environment = {"TMPDIR": str(scratch), **environment}
        return ControllerProgram(command, tmp_path / "controller.log", environment)

    return start
