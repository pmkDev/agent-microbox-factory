"""T2: the controller's image, between the fake GitHub and the fake AMP. Needs Docker.

    docker build --file packages/factory/Dockerfile --tag factory .
    FACTORY_IMAGE=factory uv run --locked pytest packages/factory/tests/t2_container.py

pytest does not collect this file by itself, because of its name.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

from container import container, image
from fake_amp import FakeAmp
from fake_github import FakeGitHub

REPOSITORY = Path(__file__).parents[3]
EXAMPLES = Path(__file__).parent / "examples"


def docker(*arguments: str) -> str:
    done = subprocess.run(
        ["docker", *arguments],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout + done.stderr


def test_the_container_reviews_a_pull_request_and_shows_its_key_nowhere(
    github: FakeGitHub, amp: FakeAmp, key_file: Path, tmp_path: Path
) -> None:
    def agent(folder: Path, _task: str) -> None:
        (folder / ".factory").mkdir()
        content = json.dumps({"schemaVersion": 1, "findings": []})
        (folder / ".factory/findings.json").write_text(content)

    amp.agent = agent
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    log = tmp_path / "container.log"
    name, controller = container(EXAMPLES / "review", key_file, github, amp.url, log)
    try:
        with controller:
            controller.wait_until(lambda: pull.reviews, patience=60)
            # As the docs say: the defaults fit the container, but for this AMP.
            docker("exec", name, "factory", "stop", "--amp-url", amp.url)
            controller.wait_until(lambda: "stopped by the operator" in controller.output())
            docker("exec", name, "factory", "resume")
        # As docs/evidence-record.md says.
        records = tmp_path / "records"
        records.mkdir()
        place = ["--volume", f"{tmp_path / 'container-state'}:/var/lib/factory:ro"]
        place += ["--volume", f"{records}:/records", "--user", f"{os.getuid()}:{os.getgid()}"]
        docker("run", "--rm", *place, image(), "export", "/records")
        assert controller.exit_code == 0
        seen = docker("logs", name) + docker("inspect", name) + docker("diff", name)
    finally:
        docker("rm", "--force", name)

    assert "No findings." in pull.reviews[0]["body"]
    (record,) = records.iterdir()
    assert json.loads(record.read_text())["reviews"][0]["findings"] == {"mustFix": 0, "optional": 0}
    secrets = [*github.key.splitlines()[1:-1], *github.tokens]
    assert not [secret for secret in secrets if secret in seen]


def test_no_key_that_lies_in_the_checkout_gets_into_the_build(tmp_path: Path) -> None:
    context = tmp_path / "checkout"
    left_out = shutil.ignore_patterns(".git", ".venv")
    shutil.copytree(REPOSITORY, context, ignore=left_out)
    (context / "local").mkdir(exist_ok=True)
    source = "packages/factory/src/factory"
    for place in ("", "local/", "packages/factory/", f"{source}/", f"{source}/schemas/"):
        (context / place / "app-key.pem").write_text("dummy-secret-0000\n")

    # The same rules for what gets in, and the result as files.
    probe = context / "packages/factory/Probe"
    probe.write_text("FROM scratch\nCOPY . /\n")
    shutil.copy(context / "packages/factory/Dockerfile.dockerignore", f"{probe}.dockerignore")
    found = tmp_path / "found"
    docker("build", "--file", str(probe), "--output", f"type=local,dest={found}", str(context))

    names = {file.relative_to(found).as_posix() for file in found.rglob("*") if file.is_file()}
    assert f"{source}/cli.py" in names
    assert f"{source}/schemas/findings.schema.json" in names
    assert not [name for name in names if name.endswith(".pem") or "/tests/" in name]
