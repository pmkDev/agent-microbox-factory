"""One commit of a target repository on its way to AMP, as the git bundle AMP takes."""

import base64
import os
import subprocess
from pathlib import Path

from factory.service import ServiceError

_TIMEOUT = 600.0
# The one ref AMP accepts in a bundle (its run interface, "Handing over a repository").
_REF = "refs/amp/base"


def bundle_commit(url: str, token: str, commit: str, folder: Path) -> Path:
    """The commit without its history, in a file in `folder`.

    Nothing of the commit is checked out or run here. The token goes to git in its environment, so
    that neither the arguments nor the bundle hold it.
    """
    bundle = folder / "start.bundle"
    _git(folder, "init", "--quiet", "--bare", "repository")
    repository = folder / "repository"
    _git(repository, "fetch", "--quiet", "--no-tags", "--depth=1", url, commit, token=token)
    _git(repository, "update-ref", _REF, commit)
    _git(repository, "bundle", "create", "--quiet", str(bundle), _REF)
    return bundle


def _git(folder: Path, *arguments: str, token: str | None = None) -> None:
    # Without the operator's settings for git: one of them could write the token to a trace.
    environment = {name: v for name, v in os.environ.items() if not name.startswith("GIT_")}
    environment |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https:http",
    }
    if token is not None:
        login = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        settings = {
            "http.extraHeader": f"Authorization: Basic {login}",
            "http.followRedirects": "false",
        }
        environment["GIT_CONFIG_COUNT"] = str(len(settings))
        for number, (key, value) in enumerate(settings.items()):
            environment[f"GIT_CONFIG_KEY_{number}"] = key
            environment[f"GIT_CONFIG_VALUE_{number}"] = value
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments, a URL and a commit from GitHub
            ["git", *arguments],  # noqa: S607
            cwd=folder,
            env=environment,
            capture_output=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ServiceError(f"git {arguments[0]} did not work: {type(error).__name__}") from error
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip()
        raise ServiceError(f"git {arguments[0]} did not work: {said}")
