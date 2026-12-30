"""Takes skills that APM has fetched over into a factory (docs/skills.md).

It reads what APM left in a folder and reaches no network. From a plugin nothing but the skills that
were asked for is copied, and what else it holds is named.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, cast

from factory.digest import digest_of_files
from factory.directory import read_factory
from factory.documents import DocumentError, read_markdown, read_yaml
from factory.foreign import (
    SOURCES_FILE,
    ForeignSkill,
    Source,
    as_document,
    sources_as_text,
    sources_in,
    wrong_in_sources,
)
from factory.problem import Problem, RefusedError
from factory.rules import FACTORY_FILE
from factory.skills import SKILL_FILE

_LOCK = "apm.lock.yaml"
# Where `--target agent-skills` puts them.
_SKILLS = ".agents/skills"
# The whole plugins.
_MODULES = "apm_modules"
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# What APM adds to the folder of a package.
_APM = ".apm"
_COPIES = ".apm/.plugin-skill-sources.json"
_NOTES = (".apm-pin", _COPIES, "apm.yml")
# Where APM looks for a plugin's manifest.
_MANIFESTS = (
    "plugin.json",
    ".github/plugin/plugin.json",
    ".claude-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".codex-plugin/plugin.json",
)
# What a plugin can also hold in its manifest instead of a file.
_IN_MANIFEST = ("hooks", "mcpServers", "lspServers")
# When the package itself is the skill, APM sets up all of it. A plugin's manifest can name any
# file, so of a plugin only what the format of skills has is taken: these folders and the texts.
_OF_A_SKILL = ("assets", "references", "scripts")
_TEXTS = re.compile(r".+\.(md|txt)|(LICENSE|LICENCE|COPYING|NOTICE)([.-].*)?", re.IGNORECASE)
# Without a manifest these are a plugin's parts by their names, and so is all that is hidden.
_HOOKS = ("hooks", "hooks.json")
_PARTS = (*_HOOKS, "agents", "bin", "commands", "output-styles", "skills")


class TakeError(Exception):
    """What was asked for cannot be taken."""


@dataclass(frozen=True)
class LeftOut:
    """What was fetched along with the skills and is not in the factory."""

    # Where it is from.
    package: str
    # The folders of the other skills there.
    skills: tuple[str, ...]
    # The files and folders at the top, and what stands in the plugin's manifest.
    rest: tuple[str, ...]


@dataclass(frozen=True)
class Taken:
    # For each skill: what is there now, and what was there before.
    skills: tuple[tuple[ForeignSkill, Source | None], ...]
    left_out: tuple[LeftOut, ...]


def take_skills(root: Path, fetched: Path, names: Sequence[str], worker: str | None) -> Taken:
    """Copies these skills into the factory `root`, for all its workers or for one, or changes
    nothing. Raises `RefusedError` when it would not be a factory that can be used with them."""
    try:
        return _take(root, fetched, names, worker)
    except OSError as error:
        # An error of `shutil` with many files has neither.
        what = f"{error.filename}: {error.strerror}" if error.strerror else str(error)
        raise TakeError(what) from error
    except RecursionError as error:
        raise TakeError(f"{fetched}: a file there is nested too deeply") from error


def _take(root: Path, fetched: Path, names: Sequence[str], worker: str | None) -> Taken:
    target = _target(root, worker)
    packages = _packages(fetched)
    skills = {
        f"{target}/{name}": _fetched(fetched, packages, name) for name in dict.fromkeys(names)
    }
    before = _sources(root)
    after = before | {folder: skill.source for folder, skill in skills.items()}
    for folder in skills:
        _check_target(root, folder, before)
    used = {skill.package.folder: skill.package for skill in skills.values()}.values()
    left_out = tuple(_left_out(package, list(skills.values())) for package in used)
    # Next to the factory, so that a finished copy only has to be renamed.
    with tempfile.TemporaryDirectory(prefix=".take-skills-", dir=root.resolve().parent) as scratch:
        whole = Path(scratch) / "factory"
        shutil.copytree(root, whole, symlinks=True)
        for folder, skill in skills.items():
            if (whole / folder).exists():
                shutil.rmtree(whole / folder)
            for file in skill.files:
                (whole / folder / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(skill.folder / file, whole / folder / file, follow_symlinks=False)
        (whole / SOURCES_FILE).write_text(sources_as_text(after), "utf-8")
        parts = read_factory(whole)
        _exchange(whole, root, [*skills, SOURCES_FILE], Path(scratch) / "before")
    now = {skill.folder: skill for skill in parts.foreign}
    return Taken(
        skills=tuple((now[folder], before.get(folder)) for folder in skills),
        left_out=left_out,
    )


# --- What was fetched ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Package:
    """One that APM has fetched, as its lock file has it."""

    # The host and the repository there.
    source: str
    commit: str
    # Whether APM fetched another one in its place.
    replaced: bool
    # Its place in that repository, or nothing for the whole one.
    path: str
    license: str | None
    # SHA-256 of the files that APM set up, by their paths from the folder.
    hashes: dict[str, str]
    # The whole of it.
    folder: Path

    @property
    def skills(self) -> set[str]:
        """The names of those that APM set up."""
        parts = [PurePosixPath(file).parts for file in self.hashes]
        return {part[2] for part in parts if len(part) > 3 and "/".join(part[:2]) == _SKILLS}


@dataclass(frozen=True)
class _Skill:
    name: str
    folder: Path
    # Those of its files that are taken, as paths from there.
    files: tuple[str, ...]
    package: _Package
    # Its folder in the package, or `.` when the package is the skill.
    place: PurePosixPath
    source: Source


def _packages(fetched: Path) -> list[_Package]:
    file = fetched / _LOCK
    try:
        locked: Any = read_yaml(file).get("dependencies")
    except DocumentError as error:
        raise TakeError(f"{file}: {error}") from error
    if not isinstance(locked, list):
        raise TakeError(f"{file}: has no list of dependencies")
    packages: list[_Package] = []
    for entry in cast("list[Any]", locked):
        if not isinstance(entry, dict):
            raise TakeError(f"{file}: a dependency cannot be read")
        packages.append(_package(fetched, file, cast("dict[str, Any]", entry)))
    return packages


def _package(fetched: Path, file: Path, entry: dict[str, Any]) -> _Package:
    def text(key: str, usual: str = "") -> str:
        value = entry.get(key)
        if value is None:
            return usual
        if not isinstance(value, str):
            raise TakeError(f"{file}: {key} of a dependency is not text")
        return value

    hashes: Any = entry.get("deployed_file_hashes") or {}
    if not isinstance(hashes, dict):
        raise TakeError(f"{file}: deployed_file_hashes of a dependency cannot be read")
    # APM leaves out the host when it is GitHub. `repo_url` is in small letters.
    host, port = text("host", "github.com"), entry.get("port")
    name, path = text("materialization_repo_url") or text("repo_url"), text("virtual_path")
    folder = PurePosixPath(text("alias") or PurePosixPath(name, path))
    if not name or any(".." in p.parts or p.is_absolute() for p in (folder, PurePosixPath(path))):
        raise TakeError(f"{file}: the place of a dependency cannot be read")
    if "@" in f"{host}{name}":
        # Not shown, because it can hold a password.
        raise TakeError(f"{file}: the source of a dependency has a sign-in in it")
    return _Package(
        source=f"{host}{f':{port}' if port else ''}/{name}",
        commit=text("resolved_commit"),
        replaced=bool(entry.get("replacement")),
        path=path,
        license=text("declared_license") or None,
        hashes={str(key): str(value) for key, value in cast("dict[Any, Any]", hashes).items()},
        folder=fetched / _MODULES / folder,
    )


def _fetched(fetched: Path, packages: list[_Package], name: str) -> _Skill:
    having = [package for package in packages if name in package.skills]
    if not having:
        there = sorted({skill for package in packages for skill in package.skills})
        raise TakeError(f"{fetched}: APM set up no skill {name!r}, only {there or 'none'}")
    if len(having) > 1:
        raise TakeError(f"{fetched}: more than one dependency has a skill {name!r}")
    (package,) = having
    folder = fetched / _SKILLS / name
    _check_files(folder, name, package)
    if package.replaced:
        raise TakeError(f"{name}: its source was replaced by another, so it is unclear")
    if not _COMMIT.fullmatch(package.commit):
        raise TakeError(f"{name}: APM's lock file names no commit for it, so its source is unknown")
    place = _place_in(package, folder, name)
    files = _files_in(folder)
    if place == PurePosixPath():
        files = [file for file in files if _of_the_skill(PurePosixPath(file), package)]
    problems: list[Problem] = []
    digest = digest_of_files(folder, files, problems)
    source = Source(
        source=package.source,
        commit=package.commit,
        path=(PurePosixPath(package.path) / place).as_posix(),
        license=_license(folder) or package.license,
        digest=digest,
    )
    document = as_document({f"skills/{name}": source})
    problems += [Problem("", str(at[-1]), reason) for at, reason in wrong_in_sources(document)]
    if problems:
        raise TakeError(f"{name}: its source cannot be kept: {problems[0]}")
    return _Skill(name, folder, tuple(files), package, place, source)


def _check_files(folder: Path, name: str, package: _Package) -> None:
    """They have to be those that APM fetched. Its hashes say which."""
    prefix = f"{_SKILLS}/{name}/"
    fetched = {
        file.removeprefix(prefix): value.removeprefix("sha256:")
        for file, value in package.hashes.items()
        if file.startswith(prefix)
    }
    try:
        there = _files_in(folder)
        for file in there:
            if stat.S_ISLNK((folder / file).lstat().st_mode):
                raise TakeError(f"{name}/{file}: symbolic links are not followed")
        now = {file: hashlib.sha256((folder / file).read_bytes()).hexdigest() for file in there}
    except OSError as error:
        raise TakeError(f"{folder}: cannot be read: {error.strerror}") from error
    for file in sorted(now.keys() | fetched.keys()):
        if now.get(file) != fetched.get(file):
            raise TakeError(f"{name}/{file}: is not what APM fetched. Fetch the skill again")


def _files_in(folder: Path) -> list[str]:
    """Everything below it that is no folder, as paths from there. Links are not followed."""

    def fail(error: OSError) -> None:
        raise error

    if folder.is_symlink():
        raise TakeError(f"{folder}: symbolic links are not followed")
    found: list[str] = []
    for where, folders, files in os.walk(folder, onerror=fail):
        here = Path(where)
        links = [name for name in folders if (here / name).is_symlink()]
        found += [(here / name).relative_to(folder).as_posix() for name in [*files, *links]]
    return sorted(found)


def _of_the_skill(file: PurePosixPath, package: _Package) -> bool:
    """Whether this file of a package that is a skill is no other part of a plugin."""
    top = file.parts[0]
    if any((package.folder / manifest).is_file() for manifest in _MANIFESTS):
        return top in _OF_A_SKILL if len(file.parts) > 1 else bool(_TEXTS.fullmatch(top))
    # The folder of one skill in a repository can have its own `agents/`, for example.
    return not top.startswith(".") and top not in (_HOOKS if package.path else _PARTS)


def _place_in(package: _Package, folder: Path, name: str) -> PurePosixPath:
    """Where the skill lies in its package. APM's lock file does not say it for every kind."""
    arrived = {file: _look(folder, PurePosixPath(file)) for file in _files_in(folder)}
    own = {file: _look(package.folder, file) for file in _own_files(package.folder)}
    same = [
        place for place in _skills_in(own) if own[place / SKILL_FILE] == arrived.get(SKILL_FILE)
    ]
    if not same:
        raise TakeError(f"{name}: is not in {package.folder}. Let APM fetch it again")

    def unlike(place: PurePosixPath) -> tuple[int, bool, bool, int, PurePosixPath]:
        """The one with the most of its files. Copies are told apart by where skills usually are."""
        others = sum(own.get(place / file) != look for file, look in arrived.items())
        return others, "skills" not in place.parts, place.name != name, len(place.parts), place

    return min(same, key=unlike)


def _skills_in(files: Iterable[PurePosixPath]) -> list[PurePosixPath]:
    return [file.parent for file in files if file.name == SKILL_FILE]


def _own_files(package: Path) -> list[PurePosixPath]:
    """The files of a package without what APM adds."""
    if not package.is_dir():
        raise TakeError(f"{package}: is missing. Let APM fetch it again")
    files = [PurePosixPath(file) for file in _files_in(package) if file not in _NOTES]
    if not (package / _COPIES).is_file():
        return files  # what is in `.apm` is the author's
    # APM copied the plugin's parts there. By name and content, because it moves them. What is no
    # copy was there before.
    outside = {_look(package, file) for file in files if file.parts[0] != _APM}
    return [file for file in files if file.parts[0] != _APM or _look(package, file) not in outside]


def _look(package: Path, file: PurePosixPath) -> tuple[str, str]:
    path = package / file
    if path.is_symlink():
        return file.name, str(path.readlink())
    return file.name, hashlib.sha256(path.read_bytes()).hexdigest()


def _license(folder: Path) -> str | None:
    try:
        named = read_markdown(folder / SKILL_FILE)[0].get("license")
    except DocumentError:
        return None  # why it is refused is said when the factory is checked
    return named if isinstance(named, str) else None


def _left_out(package: _Package, taken: Sequence[_Skill]) -> LeftOut:
    files = _own_files(package.folder)
    arrived = {
        skill.place / file for skill in taken if skill.package == package for file in skill.files
    }
    # One inside of a taken skill, such as a template, can have arrived as a part of it.
    skills = {place for place in _skills_in(files) if place / SKILL_FILE not in arrived}
    # At the top of these not everything is left out, so the files are named.
    partly = {file.parts[0] for file in arrived} | {
        place.parts[0] for place in skills if place.parts
    }
    rest: set[str] = set()
    for file in files:
        if file in arrived or any(
            place in file.parents for place in skills if place != PurePosixPath()
        ):
            continue
        top = file.parts[0]
        whole = len(file.parts) > 1 and top not in partly and top != _APM
        rest.add(f"{top}/" if whole else str(file))
    return LeftOut(
        package=str(PurePosixPath(package.source, package.path)),
        skills=tuple(sorted(map(str, skills))),
        rest=tuple(sorted(rest | set(_in_manifests(package.folder)))),
    )


def _in_manifests(package: Path) -> Iterator[str]:
    """What stands in a manifest and not in a file of its own."""
    for name in _MANIFESTS:
        try:
            manifest: Any = json.loads((package / name).read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(manifest, dict):
            yield from (f"{name}: {key}" for key in _IN_MANIFEST if key in manifest)
    try:
        needed: Any = read_yaml(package / "apm.yml").get("dependencies")
    except DocumentError:
        needed = None
    if isinstance(needed, dict):
        yield from (
            f"apm.yml: {key}" for key, what in cast("dict[str, Any]", needed).items() if what
        )


# --- The factory --------------------------------------------------------------------------------


def _target(root: Path, worker: str | None) -> str:
    """The folder that the skills go to."""
    if not (root / FACTORY_FILE).is_file():
        raise RefusedError([Problem(FACTORY_FILE, "", "is missing")])
    if worker is None:
        return "skills"
    if not re.fullmatch(r"[^/]+", worker) or not (root / f"workers/{worker}/worker.md").is_file():
        raise TakeError(f"{root}: has no worker {worker!r}")
    return f"workers/{worker}/skills"


def _sources(root: Path) -> dict[str, Source]:
    file = root / SOURCES_FILE
    if not os.path.lexists(file):
        return {}
    try:
        document = read_yaml(file)
    except DocumentError as error:
        raise RefusedError([Problem(SOURCES_FILE, "", str(error))]) from error
    if wrong := list(wrong_in_sources(document)):
        raise RefusedError(
            [Problem(SOURCES_FILE, ".".join(map(str, at)), reason) for at, reason in wrong]
        )
    return sources_in(document)


def _check_target(root: Path, folder: str, sources: dict[str, Source]) -> None:
    """Nobody's own work may be there. A foreign skill that nobody changed can be fetched again."""
    parts = PurePosixPath(folder).parts
    for end in range(1, len(parts) + 1):
        if (root / Path(*parts[:end])).is_symlink():
            raise RefusedError(
                [Problem("/".join(parts[:end]), "", "symbolic links are not followed")]
            )
    files = _files_in(root / folder) if (root / folder).exists() else []
    if not files:
        return
    if folder not in sources:
        raise TakeError(f"{root}/{folder}: is a skill of its own. Remove it first to replace it")
    problems: list[Problem] = []
    if digest_of_files(root / folder, files, problems) != sources[folder].digest:
        raise TakeError(f"{root}/{folder}: was changed by hand. Remove it first to replace it")


def _exchange(new: Path, root: Path, names: Sequence[str], before: Path) -> None:
    """Moves these files and folders from `new` to `root`. When that fails, `root` is as before."""
    done: list[str] = []
    try:
        for name in names:
            done.append(name)
            (before / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            if (root / name).exists():
                (root / name).rename(before / name)
            (new / name).rename(root / name)
    except BaseException:
        for name in reversed(done):
            if (before / name).exists():
                if (root / name).is_dir():
                    shutil.rmtree(root / name)
                (before / name).rename(root / name)
            elif not (new / name).exists():
                (root / name).rename(new / name)
        raise
