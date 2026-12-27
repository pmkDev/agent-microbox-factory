"""Whether a bug is proven: judged by facts about runs, not by what an agent says about them.

docs/adr/0003-proof-of-a-bug-fix.md has the rules. Everything that comes out of here is for people:
the text of a comment, and the label that says how it stands with the issue.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from factory.amp import Check
from factory.answer import NoAnswerError, read_answer, schema_text
from factory.findings import as_text, holds_credential
from factory.labels import NEEDS_INFO, READY_FOR_HUMAN
from factory.patch import Change, UnreadablePatchError, matching, read_patch

REPRODUCTION_FILE = ".factory/reproduction.json"
_SCHEMA = "reproduction.schema.json"
# AMP runs the checks on a patch only, so the baseline needs one. No check should mind this file.
_BASELINE_FILE = ".factory/baseline"
BASELINE_TASK = f"mkdir -p .factory && echo 'Only the checks matter.' > {_BASELINE_FILE}\n"

# Never touched by an agent's patch: what configures CI and AMP, and what names dependencies. The
# list for people is in docs/factory-format.md.
_ALWAYS_PROTECTED = (
    ".github/**",
    ".amp.toml",
    ".microbox.toml",
    *(
        f"**/{name}"
        for name in (
            *("package.json", "package-lock.json", "npm-shrinkwrap.json", ".npmrc"),
            *("yarn.lock", ".yarnrc.yml", "pnpm-lock.yaml", "pnpm-workspace.yaml"),
            *("bun.lock", "bun.lockb", "deno.json", "deno.jsonc", "deno.lock"),
            *("pyproject.toml", "uv.lock", "poetry.lock", "pdm.lock", "Pipfile", "Pipfile.lock"),
            *("setup.py", "setup.cfg", "requirements*.txt", "requirements*.in"),
            *("Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "go.work", "go.work.sum"),
            *("Gemfile", "Gemfile.lock", "*.gemspec", "composer.json", "composer.lock"),
            *("pom.xml", "build.gradle", "build.gradle.kts", "gradle.lockfile"),
            *("settings.gradle", "settings.gradle.kts", "libs.versions.toml"),
            *("*.csproj", "*.fsproj", "packages.lock.json", "Directory.Packages.props"),
            *("mix.exs", "mix.lock", "pubspec.yaml", "pubspec.lock"),
            *("Package.swift", "Package.resolved"),
        )
    ),
)
# What a terminal takes as colors. A runner may print them around the name of a test.
_COLORS = re.compile(r"\x1b\[[0-9;:]*[A-Za-z]")
# How test runners mark a test that failed, in the line with its name.
_FAILED = re.compile(
    r"\b(?:FAIL|FAILED|FAILURE|Failed|panicked)\b|\bnot ok\b(?!.*# (?:TODO|SKIP))"
    r"|^ERROR: |^\s*\d+\) |[✕✖✗✘\u00d7●]"
)
_LONGEST_OUTPUT = 4000
_LONGEST_PATCH = 20_000
_MOST_OUTPUTS = 3
_MOST_FILES = 20


@dataclass(frozen=True)
class Proof:
    """Whether the proof that a stage requires holds, for the evidence record."""

    holds: bool
    # Why it does not.
    reason: str | None = None
    # The runs that it rests on.
    runs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Outcome:
    """What came of a work item."""

    # What is said on GitHub at the end, and the label that an issue gets.
    text: str
    label: str = READY_FOR_HUMAN
    # Why the work ends without what the factory was to deliver.
    aborted: str = ""
    # None when it did not come to a proof, or none is required.
    proof: Proof | None = None
    # Nothing that another run could change: a person has to take over.
    is_final: bool = False
    # How many findings a review has.
    must_fix: int | None = None
    optional: int | None = None


def reproduction_schema() -> str:
    return schema_text(_SCHEMA)


def has_ended(check: Check) -> bool:
    """Whether its result says something about the patch, and would be the same the next time."""
    return check.result in ("passed", "failed")


def broken_baseline(checks: Sequence[Check], outputs: Mapping[str, str] | None) -> str | None:
    """Why nothing can be proven on a commit whose checks came to this, or None when all passed.

    The outputs are None when they are too large to be read. The agent's run would hardly print
    less, and what its checks print is the proof. So the work ends before that run is paid.
    """
    if not checks:
        return (
            "This repository has no checks in its `.amp.toml`. Without them nothing shows that a "
            "test fails because of the bug, so a bugfix factory cannot work here."
        )
    if outputs is None:
        return (
            "What the repository's checks printed is too large to be read, so it could not show "
            f"that a test fails because of the bug.\n\n{_shown_checks(checks, [], {})}"
        )
    wrong = [check for check in checks if check.result != "passed"]
    if not wrong:
        return None
    return (
        "The repository's own checks do not pass on this commit, before anything was changed. A "
        f"check that is red already proves nothing.\n\n{_shown_checks(checks, wrong, outputs)}"
    )


def judge_reproduction(
    patch: str,
    checks: Sequence[Check],
    outputs: Mapping[str, str],
    test_paths: Iterable[str],
    protected_paths: Iterable[str],
) -> Outcome:
    """What the run of a worker proves that was to write a test which fails because of the bug.

    The checks passed on the start commit: without that, nobody asks.
    """
    try:
        answer = read_answer(patch, REPRODUCTION_FILE, _SCHEMA)
        everything = read_patch(patch)
    except NoAnswerError as error:
        return _unproven("The run did not say what came of it.", as_text(str(error)))
    except UnreadablePatchError as error:
        return _unproven("The patch of the run cannot be read.", as_text(str(error)))
    changes = [change for change in everything if REPRODUCTION_FILE not in change.paths]
    test: str | None = answer["test"]
    tried = f"**What was tried**\n\n{as_text(answer['tried'])}"
    question = f"**The question**\n\n{as_text(answer['question'])}"

    paths = {path for change in changes for path in change.paths}
    if protected := matching(paths, [*_ALWAYS_PROTECTED, *protected_paths]):
        outcome = _unproven("The patch touches protected files.", _listed(protected), tried)
        return replace(outcome, is_final=True)
    if elsewhere := sorted(paths - set(matching(paths, test_paths))):
        reason = "The patch touches files that are no tests."
        return _unproven(reason, _listed(elsewhere), tried)
    if test is None:
        return _not_reproduced("The bug could not be reproduced.", tried, question)

    shown = f"**The test**\n\n{_shown_patch(changes)}"
    if not _is_new(test, changes):
        reason = "The patch adds no test with the name that the agent gave."
        return _unproven(reason, as_text(test), tried, shown)
    if any(test in (part, part.partition(".")[0]) for path in paths for part in path.split("/")):
        reason = "The new test has the name of its file, so its name in a check says nothing."
        return _unproven(reason, as_text(test), tried, shown)
    if not checks:
        return _unproven("AMP ran no checks on the patch.", tried, shown)
    if wrong := [check for check in checks if not has_ended(check)]:
        reason = "A check did not come to an end, so nothing is proven."
        return _unproven(reason, _shown_checks(checks, wrong, outputs), tried, shown)
    failed = [check for check in checks if check.result == "failed"]
    if not failed:
        text = (
            "The bug could not be reproduced: a test was written for it, and it passes on this "
            "commit."
        )
        return _not_reproduced(text, tried, shown, question)
    naming = [c for c in failed if _reports(test, outputs.get(c.name, ""), changes)]
    results = _shown_checks(checks, naming or failed, outputs)
    if not naming:
        reason = "A check fails, but what it prints does not say that the new test failed."
        return _unproven(reason, as_text(test), results, tried, shown)
    proven = (
        "The bug is reproduced: this new test fails on this commit, and without it every check "
        "passes. Whether it fails for the right reason is for a person to judge.\n\n"
        f"{as_text(test)}"
    )
    return Outcome("\n\n".join([proven, tried, shown, results]), proof=Proof(True))


def _not_reproduced(reason: str, *parts: str) -> Outcome:
    text = "\n\n".join([reason, *parts])
    return Outcome(text, NEEDS_INFO, aborted=reason, proof=Proof(False, reason))


def _unproven(reason: str, *parts: str) -> Outcome:
    text = "\n\n".join(["The bug is not proven.", reason, *parts])
    return Outcome(text, aborted=reason, proof=Proof(False, reason))


def _is_new(test: str, changes: Sequence[Change]) -> bool:
    return any(_names(test, c.added) for c in changes) and not any(
        _names(test, c.old) for c in changes
    )


def _names(test: str, text: str) -> bool:
    """Whether this text holds the name, and not only as a part of a longer one."""
    return re.search(rf"(?<!\w){re.escape(test)}(?!\w)", _COLORS.sub("", text)) is not None


def _reports(test: str, output: str, changes: Sequence[Change]) -> bool:
    """Whether a check that failed says so about this test.

    Its name alone does not say it: a formatter shows the lines of a file, a linter names what it
    does not like, and some runners list every test. In doubt a line does not count, and a person
    looks at the issue.
    """
    output = _COLORS.sub("", output)
    if REPRODUCTION_FILE in output or '"tried"' in output:
        return False  # it shows the agent's answer, which may say anything
    paths = sorted((path for change in changes for path in change.paths), key=len, reverse=True)
    source = [line for change in changes for line in change.added.split("\n")]
    known = [_words(line) for line in source if _names(test, line)]
    known = [words for words in known if words != _words(test)]
    for line in output.split("\n"):
        for path in paths:  # a file may have failed as a whole, before any test
            line = line.replace(path, "")
        # Linters put a name in quotes. Of the test runners only Rust's does.
        is_quoted = re.search(rf"[`'\"]{re.escape(test)}[`'\"]", line) and "panicked" not in line
        if (
            _names(test, line)
            and _FAILED.search(line.replace(test, ""))
            and not is_quoted
            and not any(_shows(line, words, test) for words in known)
        ):
            return True
    return False


def _shows(line: str, source: list[str], test: str) -> bool:
    """Whether this line shows that line of the patch, or a part of it, after a line number."""
    shown = _words(line)
    if _holds(shown, source):
        return True
    while shown != _words(test):
        if _holds(source, shown):
            return True
        if not shown or not shown[0].isdigit():
            return False
        shown = shown[1:]
    return False


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


def _holds(words: list[str], part: list[str]) -> bool:
    starts = range(len(words) - len(part) + 1)
    return any(words[start : start + len(part)] == part for start in starts)


def _listed(paths: Sequence[str]) -> str:
    more = [f"and {len(paths) - _MOST_FILES} more"] if len(paths) > _MOST_FILES else []
    return as_text("\n".join([*paths[:_MOST_FILES], *more]))


def _shown_patch(changes: Sequence[Change]) -> str:
    text = "".join(change.text for change in changes)
    if len(text) > _LONGEST_PATCH:
        return "It is too long to be shown here. AMP has it as the patch of the run."
    return as_text(text)


def _shown_checks(
    checks: Sequence[Check], of_interest: Sequence[Check], outputs: Mapping[str, str]
) -> str:
    """The result of each check, and the end of what the interesting ones printed."""
    parts = ["**The checks**", as_text("\n".join(f"{c.name}: {c.result}" for c in checks))]
    for check in of_interest[:_MOST_OUTPUTS]:
        output = _COLORS.sub("", outputs.get(check.name, "")).strip()
        name = re.sub(r"[^\w-]", "", check.name)
        # Asked of the whole text: half a credential does not look like one.
        if holds_credential(output):
            parts += [f"What `{name}` printed holds something that looks like a credential."]
        elif output:
            parts += [f"The end of what `{name}` printed:", as_text(output[-_LONGEST_OUTPUT:])]
    return "\n\n".join(parts)
