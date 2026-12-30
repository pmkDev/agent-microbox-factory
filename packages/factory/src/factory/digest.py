"""One number for the state of many files (docs/factory-format.md, "Fingerprint")."""

import hashlib
import os
import stat
from collections.abc import Iterable
from pathlib import Path

from factory.problem import Problem


def digest_of_files(root: Path, files: Iterable[str], problems: list[Problem]) -> str:
    """The same for the same files below `root`, wherever it is. What cannot be read is a problem,
    and then the digest means nothing."""
    whole = hashlib.sha256()
    for name, file in sorted((os.fsencode(file), file) for file in files):
        try:
            with (root / file).open("rb") as content:
                digest = hashlib.file_digest(content, "sha256").hexdigest()
                kind = "x" if is_executable(os.fstat(content.fileno()).st_mode) else "-"
        except OSError as error:
            problems.append(Problem(file, "", f"cannot be read: {error.strerror}"))
            continue
        whole.update(f"{digest} {kind} ".encode() + name + b"\0")
    return whole.hexdigest()


def is_executable(mode: int) -> bool:
    """As git has it, which keeps nothing else of a file's mode."""
    return bool(mode & stat.S_IXUSR)
