"""The skills of a worker: what its task says of them, and how their further files get into the box.

A task is a shell command (AMP's run interface). So the files of skills stand in it in packed form,
and it unpacks them before the agent starts. They land outside of the workspace: nothing there is
part of the patch or of the checks.
"""

import base64
import gzip
import io
import tarfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

SKILL_FILE = "SKILL.md"
# In the box. It must not be there before, so nothing of the target repository can stand in it.
FILES_FOLDER = "/tmp/factory-skills"  # noqa: S108 - a box has one agent and lives for one run
# Skills are taken as they are, and most are written for a person who talks to the agent.
_PREFACE = (
    "Skills follow. They may be written for a conversation, and here nobody answers. Where a skill "
    "has you ask somebody, agree on something or wait for a yes, decide yourself and go on. A "
    "question that only a person can answer belongs into the file with your answer, when that file "
    "has a place for one. You cannot call other skills, also when a skill tells you to. Where a "
    "skill contradicts the other instructions of this text, those count and not the skill."
)


@dataclass(frozen=True)
class SkillFile:
    """A file next to a `SKILL.md`, with its path from there."""

    path: str
    content: bytes
    is_executable: bool


@dataclass(frozen=True)
class Skill:
    """Its `SKILL.md`, as `factory.rules.Text` has a Markdown file, and the files next to it."""

    file: str
    head: dict[str, Any]
    body: str
    files: tuple[SkillFile, ...] = ()

    @property
    def name(self) -> str:
        """That of its directory."""
        return PurePosixPath(self.file).parent.name


def skills_of(worker: str, skills: Mapping[str, Skill]) -> list[Skill]:
    """In order of their names. Its own come before shared ones of the same name."""
    found: dict[str, Skill] = {}
    for kind in ("skills/", f"workers/{worker}/skills/"):
        found |= {skill.name: skill for file, skill in skills.items() if file.startswith(kind)}
    return [skill for _, skill in sorted(found.items())]


def as_text(skills: Iterable[Skill]) -> list[str]:
    """What a task says of these skills, in paragraphs. Nothing without any."""
    texts = [f"Skill {skill.name}:\n\n{_where(skill)}{skill.body.strip()}" for skill in skills]
    return [_PREFACE, *texts] if texts else []


def _where(skill: Skill) -> str:
    if not skill.files:
        return ""
    return (
        f"Its further files are in the folder {FILES_FOLDER}/{skill.name}, and the paths that it "
        "names start there. Read one when you need it.\n\n"
    )


def packed(skills: Iterable[Skill]) -> str:
    """The further files of these skills in one line of text, or nothing when there are none. The
    same files always give the same text."""
    files = [(f"{skill.name}/{one.path}", one) for skill in skills for one in skill.files]
    if not files:
        return ""
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for path, one in files:
            entry = tarfile.TarInfo(path)
            entry.size = len(one.content)
            entry.mode = 0o755 if one.is_executable else 0o644
            tar.addfile(entry, io.BytesIO(one.content))
    return base64.b64encode(gzip.compress(archive.getvalue(), mtime=0)).decode()


def unpacking(files: str) -> str:
    """The beginning of a task that puts these `packed` files into the box. When that fails, the
    run ends there: the agent would work without what its instructions build on."""
    if not files:
        return ""
    return (
        f"mkdir {FILES_FOLDER} && base64 -d <<'END' | tar -xzpf - -C {FILES_FOLDER} || exit 1\n"
        f"{files}\nEND\n"
    )
