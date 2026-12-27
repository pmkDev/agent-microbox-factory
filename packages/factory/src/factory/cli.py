"""The `factory` command."""

import argparse
import signal
import sys
from pathlib import Path
from urllib.parse import urlsplit

from factory.amp import Amp
from factory.controller import Controller
from factory.directory import Factory, load_factory
from factory.github import GitHub, KeyFileError
from factory.plan import load_plan
from factory.problem import RefusedError


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="factory")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser(
        "check",
        help="say whether a factory directory can be used, without starting anything",
        description="Exits with 0 when the directory is accepted and with 1 when it is refused.",
    )
    check.add_argument("directory", type=Path)
    _describe_run(
        commands.add_parser(
            "run",
            help="carry out a factory: find work on GitHub and have it done by AMP",
            description="Runs until it is stopped (docs/controller.md).",
            formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        )
    )
    options = parser.parse_args(arguments)
    try:
        return _run(options) if options.command == "run" else _check(options.directory)
    except RefusedError as refused:
        print(_one_line(f"{options.directory}: refused"), file=sys.stderr)
        for problem in refused.problems:
            print(f"  {_one_line(str(problem))}", file=sys.stderr)
        return 1


def _check(directory: Path) -> int:
    factory = load_factory(directory)
    print(_one_line(f"{directory}: accepted"))
    for line in _summary(factory):
        print(f"  {_one_line(line)}")
    return 0


def _describe_run(run: argparse.ArgumentParser) -> None:
    run.add_argument("directory", type=Path, help="the factory directory")
    run.add_argument("--app-id", required=True, help="the id of the GitHub App")
    run.add_argument("--key-file", required=True, type=Path, help="the App's private key")
    run.add_argument("--amp-url", type=_url, default="http://127.0.0.1:8080", help="AMP")
    run.add_argument(
        "--github-api-url", type=_url, default="https://api.github.com", help="GitHub's API"
    )
    run.add_argument("--github-url", type=_url, default="https://github.com", help="git on GitHub")
    run.add_argument(
        "--poll-seconds", type=_seconds, default=60.0, help="the time between two looks"
    )


def _url(text: str) -> str:
    """Tokens and tasks travel to it, so it is encrypted or on this machine."""
    url = urlsplit(text)
    local = url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost", "::1")
    if not (url.hostname and (url.scheme == "https" or local)):
        raise argparse.ArgumentTypeError("must be https://…, or http:// on this machine")
    return text.rstrip("/")


def _seconds(text: str) -> float:
    seconds = float(text)
    if not 0 < seconds <= 3600:
        raise argparse.ArgumentTypeError("must be more than 0 and at most 3600")
    return seconds


def _run(options: argparse.Namespace) -> int:
    plan = load_plan(options.directory)
    try:
        github = GitHub(options.github_api_url, options.app_id, options.key_file.read_text())
    except (OSError, UnicodeDecodeError) as error:
        reason = getattr(error, "strerror", None) or "not a text file"
        _say(f"{options.key_file}: cannot be read: {reason}")
        return 1
    except KeyFileError as error:
        _say(f"{options.key_file}: {error}")
        return 1
    _say(f"looking for work in {', '.join(plan.repositories)} every {options.poll_seconds:g} s")
    controller = Controller(plan, github, options.github_url, Amp(options.amp_url), _say)
    # Raises KeyboardInterrupt, as Ctrl-C does: it also ends a request that nobody answers.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        controller.work(options.poll_seconds)
    except KeyboardInterrupt:
        _say("stopped")
    return 0


def _say(text: str) -> None:
    print(_one_line(text), file=sys.stderr, flush=True)


def _summary(factory: Factory) -> list[str]:
    stages = ", ".join(f"{stage.name} (proof: {stage.proof})" for stage in factory.stages)
    return [
        f"name: {factory.name}",
        f"repositories: {', '.join(factory.repositories)}",
        f"foreman: {factory.foreman}",
        f"workers: {', '.join(factory.workers)}",
        f"stages: {stages}",
        f"automations: {', '.join(factory.automations) or 'none'}",
    ]


def _one_line(text: str) -> str:
    """Text from a directory cannot start a line, steer a terminal or command a GitHub runner.

    A runner takes `::` at the start of a line, and `##[` anywhere in it, as a command.
    """
    line = "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)
    if line.lstrip().startswith("::"):
        line = line.replace("::", r"\x3a\x3a", 1)
    return line.replace("##[", r"#\x23[")


def entrypoint() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entrypoint()
