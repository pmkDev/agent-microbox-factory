"""The controller as its container, as docs/controller.md starts it."""

import os
import uuid
from collections.abc import Callable
from pathlib import Path

from controller_program import ControllerProgram
from fake_github import APP_ID, FakeGitHub

StartContainer = Callable[..., ControllerProgram]


def image() -> str:
    """The image under test. Without one these tests fail, they are never skipped."""
    name = os.environ.get("FACTORY_IMAGE")
    assert name, "FACTORY_IMAGE must name the image, built from packages/factory/Dockerfile"
    return name


def container(
    factory: Path,
    key_file: Path,
    github: FakeGitHub,
    amp_url: str,
    log: Path,
    *options: str,
    page: Path | None = None,
) -> tuple[str, ControllerProgram]:
    """The container's name, and the container, which starts with the `with` block. `page` is the
    folder in which the page finds the controller's interface."""
    name = f"factory-test-{uuid.uuid4().hex[:12]}"
    state = log.with_name("container-state")
    state.mkdir()
    command = ["docker", "run", "--name", name, "--network", "host"]
    command += ["--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL"]  # noqa: S108 - in the container
    command += ["--security-opt", "no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}"]
    command += ["--volume", f"{key_file}:/run/factory/app-key.pem:ro"]
    command += ["--volume", f"{factory}:/run/factory/directory:ro"]
    command += ["--volume", f"{state}:/var/lib/factory"]
    if page is not None:
        command += ["--volume", f"{page}:/run/page"]
        options = (*options, "--interface", "/run/page/controller.sock")
    command += [image(), "run", "/run/factory/directory", "--app-id", APP_ID]
    command += ["--key-file", "/run/factory/app-key.pem", "--poll-seconds", "0.5"]
    command += ["--github-api-url", f"{github.url}/api", "--github-url", github.url]
    return name, ControllerProgram([*command, "--amp-url", amp_url, *options], log)
