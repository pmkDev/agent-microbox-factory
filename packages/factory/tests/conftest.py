import json
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from controller_program import ControllerProgram
from fake_amp import FakeAmp
from fake_github import APP_ID, FakeGitHub

EXAMPLES = Path(__file__).parent / "examples"


@pytest.fixture
def github(tmp_path: Path) -> Iterator[FakeGitHub]:
    fake = FakeGitHub(tmp_path)
    yield fake
    fake.close()
    # In no scenario does the controller write anything but tokens and comments.
    for request in fake.requests:
        if request.path.startswith("/api/") and request.method != "GET":
            assert request.method == "POST"
            if re.fullmatch(r"/api/repos/acme/shop/pulls/\d+/reviews", request.path):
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
def start(
    github: FakeGitHub, amp: FakeAmp, key_file: Path, tmp_path: Path
) -> Callable[..., ControllerProgram]:
    """Starts the controller between the two fakes, with the review example."""

    def start(
        directory: Path = EXAMPLES / "review", *options: str, **environment: str
    ) -> ControllerProgram:
        command = [sys.executable, "-m", "factory.cli", "run", str(directory)]
        command += ["--app-id", APP_ID, "--key-file", str(key_file), "--poll-seconds", "0.1"]
        command += ["--github-api-url", f"{github.url}/api", "--github-url", github.url]
        command += ["--amp-url", amp.url, *options]
        scratch = tmp_path / "scratch"
        scratch.mkdir(exist_ok=True)
        environment = {"TMPDIR": str(scratch), **environment}
        return ControllerProgram(command, tmp_path / "controller.log", environment)

    return start
