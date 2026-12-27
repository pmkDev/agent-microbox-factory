"""The `factory` command."""

import argparse
import sys
from pathlib import Path

from factory.directory import Factory, load_factory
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
    directory: Path = parser.parse_args(arguments).directory

    try:
        factory = load_factory(directory)
    except RefusedError as refused:
        print(_one_line(f"{directory}: refused"), file=sys.stderr)
        for problem in refused.problems:
            print(f"  {_one_line(str(problem))}", file=sys.stderr)
        return 1
    print(_one_line(f"{directory}: accepted"))
    for line in _summary(factory):
        print(f"  {_one_line(line)}")
    return 0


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
