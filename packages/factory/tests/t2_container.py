"""T2: the controller's image, between the fake GitHub and the fake AMP, and the page next to it, as
a browser shows it. Needs Docker with Compose, and Google Chrome or Chromium (CHROME names another
program).

    docker build --file packages/factory/Dockerfile --tag factory .
    FACTORY_IMAGE=factory uv run --locked pytest packages/factory/tests/t2_container.py

pytest does not collect this file by itself, because of its name.
"""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from container import container, image
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from fake_prometheus import FakePrometheus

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


def test_the_image_knows_the_commit_that_it_was_built_from() -> None:
    commit = "0123456789abcdef0123456789abcdef01234567"
    file = REPOSITORY / "packages/factory/Dockerfile"
    for given, said in ((["--build-arg", f"COMMIT={commit}"], commit), ([], "unknown")):
        built = docker("build", "--quiet", "--file", str(file), *given, str(REPOSITORY)).strip()
        assert docker("run", "--rm", built, "--version").endswith(f" (commit {said})\n")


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


# --- The page -------------------------------------------------------------------------------------

COMPOSE = REPOSITORY / "packages/page/compose.yaml"
PORT = 18090
PAGE = f"http://127.0.0.1:{PORT}/"
# If it were taken for markup, it would change the title of the page.
ATTACK = "<img src=x onerror=\"document.title='taken'\"><b>bold</b>"
AS_TEXT = "&lt;img src=x onerror=\"document.title='taken'\"&gt;&lt;b&gt;bold&lt;/b&gt;"


class Page:
    """Both containers of the page, as docs/page.md starts them."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._environment = {
            **os.environ,
            "FACTORY_USER": f"{os.getuid()}:{os.getgid()}",
            "FACTORY_PAGE_DIR": str(folder),
            "FACTORY_PAGE_PORT": str(PORT),
        }

    def compose(self, *arguments: str) -> str:
        command = ["docker", "compose", "--project-name", "factory-page-test"]
        done = subprocess.run(
            [*command, "--file", str(COMPOSE), *arguments],
            capture_output=True,
            text=True,
            check=False,
            env=self._environment,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    def container(self, service: str) -> str:
        return self.compose("ps", "--quiet", service).strip()

    def python(self, service: str, program: str) -> str:
        """What this program says in the container."""
        return self.compose("exec", "--no-TTY", service, "python", "-c", program).strip()


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Page]:
    folder = tmp_path / "page"
    folder.mkdir()
    page = Page(folder)
    page.compose("up", "--build", "--detach")
    yield page
    page.compose("down", "--volumes")


def in_a_browser(address: str, profile: Path) -> str:
    """The document after some seconds, as HTML."""
    names = [os.environ.get("CHROME"), "google-chrome", "chromium"]
    chrome = next((found for name in names if name and (found := shutil.which(name))), None)
    assert chrome, "Google Chrome or Chromium is needed, or CHROME must name one"
    command = [chrome, "--headless", "--disable-gpu", f"--user-data-dir={profile}"]
    command += ["--no-sandbox"] if os.getuid() == 0 else []
    command += ["--no-proxy-server", "--virtual-time-budget=8000", "--dump-dom", address]
    done = subprocess.run(command, capture_output=True, text=True, check=True, timeout=120)
    return done.stdout


def test_the_page_shows_a_run_and_its_log_as_text(
    page: Page, github: FakeGitHub, amp: FakeAmp, key_file: Path, tmp_path: Path
) -> None:
    amp.still_running = 1_000_000
    pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review", title=ATTACK)
    amp.usage = {"cost_usd": 0.4996, "incomplete": None}
    prometheus = FakePrometheus()
    prometheus.samples.append(("amp_pii_detections_total", {"entity_type": ATTACK}, "4711"))
    alert = {"labels": {"alertname": ATTACK}, "annotations": {"summary": f"It says {ATTACK}"}}
    prometheus.alerts = [{**alert, "state": "firing", "activeAt": "2026-12-27T10:00:00Z"}]
    log = tmp_path / "container.log"
    options = "--prometheus-url", prometheus.url, "--free-mode"
    name, controller = container(
        EXAMPLES / "review", key_file, github, amp.url, log, *options, page=page.folder
    )
    try:
        with controller:
            controller.wait_until(lambda: amp.runs, patience=60)
            controller.wait_until(lambda: "started run" in controller.output())
            ((run_id, run),) = amp.runs.items()
            run.log += [
                {"sequence": 1, "type": "model_message", "text": f"I say {ATTACK}"},
                {"sequence": 2, "type": "tool_call", "tool": ATTACK, "input": {ATTACK: ATTACK}},
                {"sequence": 3, "type": ATTACK, "text": "of a later AMP"},
            ]
            overview = in_a_browser(PAGE, tmp_path / "browser")
            followed = in_a_browser(f"{PAGE}#run={run_id}", tmp_path / "browser")
            run.still_running = 0
            controller.wait_until(lambda: pull.reviews)
            reviewed = in_a_browser(PAGE, tmp_path / "browser")
            # The work goes on without the page, and without AMP's monitoring.
            page.compose("stop")
            prometheus.close()
            amp.still_running = 0
            second = github.open_pull({"price.py": "price = 3\n"}, "ready-for-review")
            controller.wait_until(lambda: second.reviews)
    finally:
        docker("rm", "--force", name)

    for shown in (overview, followed):
        assert "<title>Factory</title>" in shown
        assert "<img" not in shown
        assert "<b>bold" not in shown
        assert AS_TEXT in shown
        assert "The controller answers." in shown
    assert "Example review factory" in overview
    assert '<p id="mode">Free mode' in overview
    assert ">Free mode</div>" in overview
    said = docker("run", "--rm", image(), "--version")
    assert f"Controller: {said.strip().removeprefix('factory ')}<" in overview
    # Of the factory, and in short of the work item that it began.
    (fingerprint,) = re.findall(r"Fingerprint: ([0-9a-f]{64})<", overview)
    assert f"Fingerprint: {fingerprint[:12]}…<" in overview
    assert f'href="{github.url}/acme/shop/pull/1"' in overview
    assert f'href="#run={run_id}"' in overview
    assert "Live log" in overview
    assert f"It says {AS_TEXT}" in overview
    assert f"4711 {AS_TEXT}" in overview
    assert 'amp-pii-service</span> <span class="state good">up' in overview
    assert "$0.4996" not in overview
    assert "$0.4996" in reviewed
    assert f"I say {AS_TEXT}" in followed
    assert "of a later AMP" in followed
    assert ">Live</p>" in followed


# Whether this address takes a connection from where the program runs.
CONNECT = """
import socket
try:
    socket.create_connection(({host!r}, {port}), timeout=5).close()
    print("connected")
except OSError:
    print("no way")
"""


def test_the_page_reaches_nothing_and_holds_nothing(page: Page, amp: FakeAmp) -> None:
    amp_port = int(amp.url.rpartition(":")[2])
    # There is something to reach: another container finds it.
    here = CONNECT.format(host="127.0.0.1", port=amp_port)
    beside = ["run", "--rm", "--network", "host", "--entrypoint", "python", "factory-page", "-c"]
    assert docker(*beside, here).strip() == "connected"

    # Its only interface is its own loopback, so no address leads anywhere, AMP's and GitHub's
    # included.
    interfaces = "import socket; print([name for _, name in socket.if_nameindex()])"
    assert page.python("page", interfaces) == "['lo']"
    assert page.python("page", here) == "no way"
    assert page.python("page", CONNECT.format(host="github.com", port=443)) == "no way"
    # The door has a network, but AMP is not in it.
    gateway = "docker inspect --format {{range.NetworkSettings.Networks}}{{.Gateway}}{{end}}"
    host = docker(*gateway.split()[1:], page.container("door")).strip()
    for address in ("127.0.0.1", host):
        way = CONNECT.format(host=address, port=amp_port)
        assert page.python("door", way) == "no way", address

    # What it is given: the folder with the controller's socket, the one with its own, no more.
    for service, targets in (("page", {"/run/interface", "/run/door"}), ("door", {"/run/door"})):
        (told,) = json.loads(docker("inspect", page.container(service)))
        assert {mount["Destination"] for mount in told["Mounts"]} == targets
        known = {"PATH", "LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256"}
        known |= {"PYTHONDONTWRITEBYTECODE", "PYTHONPATH"}
        assert {entry.partition("=")[0] for entry in told["Config"]["Env"]} <= known
        assert told["HostConfig"]["ReadonlyRootfs"]
        assert told["HostConfig"]["CapDrop"] == ["ALL"]
        assert told["Config"]["User"] == f"{os.getuid()}:{os.getgid()}"
        assert not told["HostConfig"]["Privileged"]
    # The browser's way in is on this machine's loopback address only.
    ports = json.loads(docker("inspect", page.container("door")))[0]["NetworkSettings"]["Ports"]
    assert ports == {"8090/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]}
