"""A factory directory: read, checked, and accepted or refused as a whole (docs/factory-format.md).

Nothing here starts anything, writes a file or reaches a network.
"""

import hashlib
import os
import re
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from factory.documents import (
    DocumentError,
    read_bytes,
    read_markdown,
    read_text,
    read_yaml,
)
from factory.problem import Problem, RefusedError
from factory.rules import FACTORY_FILE, Parts, Text, wrong_between
from factory.shape import wrong_in_automation, wrong_in_factory, wrong_in_skill, wrong_in_worker
from factory.skills import SKILL_FILE, Skill, SkillFile
from factory.subset import DIRECTORIES, EXTENSION, SHARED, Place

_DEEPEST_DIRECTORY = 10
_SKILL = re.compile(r"(?:workers/[^/]+/)?skills/[^/]+/SKILL\.md")


@dataclass(frozen=True)
class Stage:
    name: str
    proof: str


@dataclass(frozen=True)
class Factory:
    """What an accepted directory says."""

    name: str
    repositories: tuple[str, ...]
    foreman: str
    workers: tuple[str, ...]
    stages: tuple[Stage, ...]
    automations: tuple[str, ...]
    fingerprint: str


def load_factory(root: Path) -> Factory:
    """The factory in this directory. Raises `RefusedError` with every reason against it."""
    parts = read_factory(root)
    return Factory(
        name=parts.factory["name"],
        repositories=tuple(f"{r['owner']}/{r['name']}" for r in parts.factory["repositories"]),
        foreman=parts.factory["blueprint"]["worker"],
        workers=tuple(parts.workers),
        stages=tuple(
            Stage(name, stage[EXTENSION]["proof"])
            for name, stage in parts.factory["blueprint"]["stages"].items()
        ),
        automations=tuple(parts.automations),
        fingerprint=parts.fingerprint,
    )


def read_factory(root: Path) -> Parts:
    """The files of an accepted directory. Raises `RefusedError` with every reason against it.

    First each file on its own, and only when all of them are right, how they fit together.
    """
    try:
        # Not `is_dir`, here and below: since Python 3.14 it says no, too, when it could not look.
        if not stat.S_ISDIR(root.stat().st_mode):
            raise NotADirectoryError
    except (FileNotFoundError, NotADirectoryError) as error:
        raise RefusedError([Problem("", "", "is not a directory")]) from error
    except OSError as error:
        raise RefusedError([Problem("", "", f"cannot be read: {error.strerror}")]) from error
    problems: list[Problem] = []
    files = _files(root, problems)
    parts = _read(root, files, problems)
    if not problems:
        problems += wrong_between(parts)
    # Last, because by now no file is there that nothing uses, whatever its size.
    fingerprint = "" if problems else _fingerprint(root, files, problems)
    if problems:
        raise RefusedError(problems)
    return replace(parts, fingerprint=fingerprint)


def _read(root: Path, files: list[str], problems: list[Problem]) -> Parts:
    def read[T](
        file: str,
        reader: Callable[[Path], T],
        wrong: Callable[[T], Iterator[tuple[Place, str]]] = lambda _: iter(()),
    ) -> T | None:
        if file not in files:
            problems.append(Problem(file, "", "is missing"))
            return None
        try:
            content = reader(root / file)
        except DocumentError as error:
            problems.append(Problem(file, "", str(error)))
            return None
        problems.extend(
            Problem(file, ".".join(map(str, place)), reason) for place, reason in wrong(content)
        )
        return content

    def read_all(
        names: list[str], wrong: Callable[[dict[str, Any]], Iterator[tuple[Place, str]]]
    ) -> dict[str, Text]:
        """Markdown files by path."""
        texts = {
            file: read(file, read_markdown, lambda content: wrong(content[0])) for file in names
        }
        return {file: Text(file, *text) for file, text in texts.items() if text is not None}

    workers = read_all(
        [f"workers/{n}/worker.md" for n in _names(files, "workers")], wrong_in_worker
    )
    automations = read_all(
        [f"automations/{n}/automation.md" for n in _names(files, "automations")],
        wrong_in_automation,
    )
    skill_texts = read_all([file for file in files if _SKILL.fullmatch(file)], wrong_in_skill)

    def next_to(skill: str) -> tuple[SkillFile, ...]:
        folder = skill.removesuffix(SKILL_FILE)
        contents = {
            file: read(file, read_bytes)
            for file in files
            if file.startswith(folder) and file != skill
        }
        return tuple(
            SkillFile(
                file.removeprefix(folder),
                content,
                is_executable=_is_executable((root / file).stat().st_mode),
            )
            for file, content in contents.items()
            if content is not None
        )

    skills = {
        file: Skill(file, text.head, text.body, next_to(file)) for file, text in skill_texts.items()
    }
    factory = read(FACTORY_FILE, read_yaml, wrong_in_factory)
    known = {FACTORY_FILE, *workers, *automations, *skills}
    known |= {
        f"{file.removesuffix(SKILL_FILE)}{one.path}"
        for file, skill in skills.items()
        for one in skill.files
    }
    return Parts(
        factory=factory or {},
        workers={file.split("/")[1]: text for file, text in workers.items()},
        automations={file.split("/")[1]: text for file, text in automations.items()},
        skills=skills,
        others={file: _text(root / file) for file in files if file not in known},
    )


def _fingerprint(root: Path, files: list[str], problems: list[Problem]) -> str:
    """The same for the same files, wherever they are. How it is made: docs/factory-format.md."""
    whole = hashlib.sha256()
    for name, file in sorted((os.fsencode(file), file) for file in files):
        try:
            with (root / file).open("rb") as content:
                digest = hashlib.file_digest(content, "sha256").hexdigest()
                kind = "x" if _is_executable(os.fstat(content.fileno()).st_mode) else "-"
        except OSError as error:
            problems.append(Problem(file, "", f"cannot be read: {error.strerror}"))
            continue
        whole.update(f"{digest} {kind} ".encode() + name + b"\0")
    return whole.hexdigest()


def _is_executable(mode: int) -> bool:
    """As git has it, which keeps nothing else of a file's mode."""
    return bool(mode & stat.S_IXUSR)


def _files(root: Path, problems: list[Problem]) -> list[str]:
    """Every regular file, as a path from the root, in order."""
    found: list[str] = []

    def walk(directory: Path) -> None:
        for path in sorted(directory.iterdir()):
            name = path.relative_to(root).as_posix()
            kind = path.lstat().st_mode
            if stat.S_ISLNK(kind):
                problems.append(Problem(name, "", "symbolic links are not followed"))
            elif name in DIRECTORIES:
                problems.append(Problem(f"{name}/", "", f"not supported: {DIRECTORIES[name]}"))
            elif re.fullmatch(r"(workers|automations|skills|workers/[^/]+/skills)/@[^/]*", name):
                problems.append(Problem(f"{name}/", "", f"not supported: {SHARED}"))
            elif stat.S_ISDIR(kind) and name.count("/") + 1 > _DEEPEST_DIRECTORY:
                problems.append(Problem(f"{name}/", "", "is nested too deeply"))
            elif stat.S_ISDIR(kind):
                try:
                    walk(path)
                except OSError as error:
                    problems.append(Problem(f"{name}/", "", f"cannot be read: {error.strerror}"))
            elif stat.S_ISREG(kind):
                found.append(name)
            else:
                problems.append(Problem(name, "", "is not a regular file"))

    try:
        walk(root)
    except OSError as error:
        problems.append(Problem("", "", f"cannot be read: {error.strerror}"))
    return found


def _names(files: list[str], kind: str) -> list[str]:
    """The names in workers/ or automations/: a directory there is one, whatever it holds."""
    return sorted({file.split("/")[1] for file in files if re.match(rf"{kind}/[^/]+/", file)})


def _text(file: Path) -> str | DocumentError:
    """A file's text, or why it has none: that matters only when something uses the file."""
    try:
        return read_text(file)
    except DocumentError as error:
        return error
