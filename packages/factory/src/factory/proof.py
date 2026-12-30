"""Whether a bug is proven: judged by facts about runs, not by what an agent says about them.

docs/adr/0003-proof-of-a-bug-fix.md has the rules. Everything that comes out of here is for people:
the text of a comment, and the label that says how it stands with the issue.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from factory.amp import Check
from factory.answer import NoAnswerError, read_answer, schema_text
from factory.criteria import CriterionState
from factory.findings import as_text, holds_credential, without_credentials
from factory.labels import NEEDS_INFO, READY_FOR_HUMAN
from factory.patch import Change, UnreadablePatchError, matching, read_patch

REPRODUCTION_FILE = ".factory/reproduction.json"
_SCHEMA = "reproduction.schema.json"
_ANSWER = (REPRODUCTION_FILE, '"tried"')
FIX_FILE = ".factory/fix.json"
BUILD_FILE = ".factory/build.json"
# AMP runs the checks on a patch only, so the baseline needs one. No check should mind this file.
_BASELINE_FILE = ".factory/baseline"
BASELINE_TASK = f"mkdir -p .factory && echo 'Only the checks matter.' > {_BASELINE_FILE}\n"

# Never touched by an agent's patch: what configures CI and AMP, and what names dependencies. The
# list for people is in docs/factory-format.md.
ALWAYS_PROTECTED = (
    ".github/**",
    ".amp.toml",
    ".microbox.toml",
    ".gitmodules",
    *(
        f"**/{name}"
        for name in (
            *("package.json", "package-lock.json", "npm-shrinkwrap.json", ".npmrc"),
            *("yarn.lock", ".yarnrc.yml", "pnpm-lock.yaml", "pnpm-workspace.yaml"),
            *("bun.lock", "bun.lockb", "deno.json", "deno.jsonc", "deno.lock"),
            *("pyproject.toml", "uv.lock", "poetry.lock", "pdm.lock", "Pipfile", "Pipfile.lock"),
            *("uv.toml", "pylock.toml", "pylock.*.toml", "pixi.toml", "pixi.lock"),
            *("setup.py", "setup.cfg", "*requirements*.txt", "*requirements*.in"),
            *("requirements/**/*.txt", "requirements/**/*.in", "constraints*.txt"),
            *("flake.nix", "flake.lock", ".cargo/config.toml", ".cargo/config"),
            *("Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "go.work", "go.work.sum"),
            *("Gemfile", "Gemfile.lock", "gems.rb", "gems.locked", "*.gemspec"),
            *("composer.json", "composer.lock"),
            *("pom.xml", "build.gradle", "build.gradle.kts", "gradle.lockfile"),
            *("settings.gradle", "settings.gradle.kts", "libs.versions.toml"),
            *("verification-metadata.xml",),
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
CREDENTIAL_ADDED = "The patch adds something that looks like a credential, so it is not shown."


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
    # What the run changed, when that is proven: its patch without the agent's answer, and the name
    # of the test in it. A byte that is not UTF-8 is there as Python's `surrogateescape` has it.
    patch: str = ""
    test_name: str = ""
    # The work ends with a proven fix or feature, for which a draft can be opened.
    is_fixed: bool = False
    # Nothing that another run could change: a person has to take over.
    is_final: bool = False
    # Where each acceptance criterion stands, when that is proven.
    criteria: tuple[CriterionState, ...] = ()
    # The files with tests that were there and are changed, when that is proven, each with the
    # number of a criterion that asks for it.
    changed_tests: tuple[tuple[str, int], ...] = ()
    # How many findings a review has.
    must_fix: int | None = None
    optional: int | None = None

    @property
    def is_proven(self) -> bool:
        return self.proof is not None and self.proof.holds


@dataclass(frozen=True)
class Solution:
    """What makes the tests pass that were written before it."""

    name: str
    # Where the agent says something about it, and by which schema.
    file: str
    schema: str
    # What is said once it is proven.
    proven: str


FIX = Solution(
    "fix",
    FIX_FILE,
    "fix.schema.json",
    "The bug is fixed: every check passes, also what failed with the test alone, and the fix "
    "touches no test and no protected file. Whether it is a good fix is for people to judge.",
)
BUILD = Solution(
    "feature",
    BUILD_FILE,
    "build.schema.json",
    "The feature is built: every check passes, also what failed with the tests alone, and the "
    "feature touches no test and no protected file. Whether it is a good one is for people to "
    "judge.",
)


def reproduction_schema() -> str:
    return schema_text(_SCHEMA)


def fix_schema() -> str:
    return schema_text(FIX.schema)


def build_schema() -> str:
    return schema_text(BUILD.schema)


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
            "test fails for want of a change, so no factory can work on an issue here."
        )
    if outputs is None:
        return (
            "What the repository's checks printed is too large to be read, so it could not show "
            f"that a new test fails.\n\n{shown_checks(checks, [], {})}"
        )
    wrong = [check for check in checks if check.result != "passed"]
    if not wrong:
        return None
    return (
        "The repository's own checks do not pass on this commit, before anything was changed. A "
        f"check that is red already proves nothing.\n\n{shown_checks(checks, wrong, outputs)}"
    )


def judge_reproduction(
    patch: bytes,
    checks: Sequence[Check],
    outputs: Mapping[str, str],
    test_paths: Iterable[str],
    protected_paths: Iterable[str],
) -> Outcome:
    """What the run of a worker proves that was to write a test which fails because of the bug.

    The checks passed on the start commit: without that, nobody asks.
    """
    try:
        answer = read_answer(patch.decode(errors="replace"), REPRODUCTION_FILE, _SCHEMA)
        everything = read_patch(patch.decode(errors="surrogateescape"))
    except NoAnswerError as error:
        return _unproven("The run did not say what came of it.", as_text(str(error)))
    except UnreadablePatchError as error:
        return _unproven("The patch of the run cannot be read.", as_text(str(error)))
    changes = [change for change in everything if change.paths != frozenset({REPRODUCTION_FILE})]
    test: str | None = answer["test"]
    tried = f"**What was tried**\n\n{as_text(answer['tried'])}"
    question = f"**The question**\n\n{as_text(answer['question'])}"

    paths = {path for change in changes for path in change.paths}
    if protected := matching(paths, [*ALWAYS_PROTECTED, *protected_paths]):
        outcome = _unproven("The patch touches protected files.", shown_paths(protected), tried)
        return replace(outcome, is_final=True)
    if elsewhere := sorted(paths - set(matching(paths, test_paths))):
        reason = "The patch touches files that are no tests."
        return _unproven(reason, shown_paths(elsewhere), tried)
    if test is None:
        return _not_reproduced("The bug could not be reproduced.", tried, question)

    if adds_credential(changes):
        return _unproven(CREDENTIAL_ADDED, tried)
    shown = f"**The test**\n\n{shown_patch(changes)}"
    if not is_new(test, changes):
        reason = "The patch adds no test with the name that the agent gave."
        return _unproven(reason, as_text(test), tried, shown)
    if any(test in (part, part.partition(".")[0]) for path in paths for part in path.split("/")):
        reason = "The new test has the name of its file, so its name in a check says nothing."
        return _unproven(reason, as_text(test), tried, shown)
    if not checks:
        return _unproven("AMP ran no checks on the patch.", tried, shown)
    if wrong := [check for check in checks if not has_ended(check)]:
        reason = "A check did not come to an end, so nothing is proven."
        return _unproven(reason, shown_checks(checks, wrong, outputs), tried, shown)
    failed = [check for check in checks if check.result == "failed"]
    if not failed:
        text = (
            "The bug could not be reproduced: a test was written for it, and it passes on this "
            "commit."
        )
        return _not_reproduced(text, tried, shown, question)
    naming = [c for c in failed if reports(test, outputs.get(c.name, ""), changes, _ANSWER)]
    results = shown_checks(checks, naming or failed, outputs)
    if not naming:
        reason = "A check fails, but what it prints does not say that the new test failed."
        return _unproven(reason, as_text(test), results, tried, shown)
    proven = (
        "The bug is reproduced: this new test fails on this commit, and without it every check "
        "passes. Whether it fails for the right reason is for a person to judge.\n\n"
        f"{as_text(test)}"
    )
    return Outcome(
        "\n\n".join([proven, tried, shown, results]),
        proof=Proof(True),
        patch=joined(changes),
        test_name=test,
    )


def judge_solution(
    kind: Solution,
    patch: bytes,
    checks: Sequence[Check],
    outputs: Mapping[str, str],
    test_paths: Iterable[str],
    protected_paths: Iterable[str],
) -> Outcome:
    """What the run of a worker proves that was to fix the bug, or to build the feature. It started
    from the old commit plus the tests that fail without that."""
    what = kind.name
    try:
        everything = read_patch(patch.decode(errors="surrogateescape"))
    except UnreadablePatchError as error:
        return _unsolved(what, "The patch of the run cannot be read.", as_text(str(error)))
    changes = [change for change in everything if change.paths != frozenset({kind.file})]
    said = f"**What the agent says about it**\n\n{_explanation(kind, patch)}"

    paths = {path for change in changes for path in change.paths}
    forbidden = [*ALWAYS_PROTECTED, *protected_paths]
    for patterns, files in ((test_paths, "tests"), (forbidden, "protected files")):
        if touched := matching(paths, patterns):
            outcome = _unsolved(what, f"The {what} touches {files}.", shown_paths(touched), said)
            return replace(outcome, is_final=True)
    if own := sorted(path for path in paths if path.split("/")[0] == ".factory"):
        reason = f"The {what} touches .factory/, which is for the answers of agents only."
        return _unsolved(what, reason, shown_paths(own), said)
    if not changes:
        return _unsolved(what, "The run changed nothing.", said)
    if adds_credential(changes):
        return _unsolved(what, CREDENTIAL_ADDED, said)
    shown = f"**The patch**\n\n{shown_patch(changes)}"
    if not checks:
        return _unsolved(what, "AMP ran no checks on the patch.", said, shown)
    if wrong := [check for check in checks if check.result != "passed"]:
        results = shown_checks(checks, wrong, outputs)
        return _unsolved(what, f"Not every check passes with the {what}.", results, said, shown)
    # Without the patch: whoever reads this has it next to it, in the pull request.
    text = "\n\n".join([kind.proven, said, shown_checks(checks, [], outputs)])
    return Outcome(text, proof=Proof(True), patch=joined(changes))


def _explanation(kind: Solution, patch: bytes) -> str:
    """The proof does not need it. So a patch without one counts all the same."""
    try:
        answer = read_answer(patch.decode(errors="replace"), kind.file, kind.schema)
    except NoAnswerError as error:
        return f"Nothing that can be used:\n\n{as_text(without_credentials(str(error)))}"
    return as_text(without_credentials(answer["explanation"]))


def _unsolved(what: str, reason: str, *parts: str) -> Outcome:
    text = "\n\n".join([f"The {what} is not proven.", reason, *parts])
    return Outcome(text, aborted=reason, proof=Proof(False, reason))


def adds_credential(changes: Sequence[Change]) -> bool:
    """Whether the patch would put one into the repository, where everybody may read it."""
    return any(holds_credential("\n".join([*c.paths, c.added])) for c in changes)


def joined(changes: Sequence[Change]) -> str:
    return "".join(change.text for change in changes)


def _not_reproduced(reason: str, *parts: str) -> Outcome:
    text = "\n\n".join([reason, *parts])
    return Outcome(text, NEEDS_INFO, aborted=reason, proof=Proof(False, reason))


def _unproven(reason: str, *parts: str) -> Outcome:
    text = "\n\n".join(["The bug is not proven.", reason, *parts])
    return Outcome(text, aborted=reason, proof=Proof(False, reason))


def is_new(test: str, changes: Sequence[Change]) -> bool:
    return any(_names(test, c.added) for c in changes) and not any(
        _names(test, c.old) for c in changes
    )


def _names(test: str, text: str) -> bool:
    """Whether this text holds the name, and not only as a part of a longer one."""
    return re.search(rf"(?<!\w){re.escape(test)}(?!\w)", _COLORS.sub("", text)) is not None


def reports(test: str, output: str, changes: Sequence[Change], answer: tuple[str, ...]) -> bool:
    """Whether a check that failed says so about this test.

    Its name alone does not say it: a formatter shows the lines of a file, a linter names what it
    does not like, and some runners list every test. In doubt a line does not count, and a person
    looks at the issue. `answer` is by what the file with the agent's answer is known.
    """
    output = _COLORS.sub("", output)
    if any(mark in output for mark in answer):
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


def mentions_failure(test: str, output: str) -> bool:
    """Whether a check that failed may say so about this test. Here a doubt counts, other than in
    `reports`: it is asked about a test that is said to pass."""
    return any(
        _names(test, line) and _FAILED.search(line.replace(test, ""))
        for line in _COLORS.sub("", output).split("\n")
    )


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


def shown_paths(paths: Sequence[str]) -> str:
    more = [f"and {len(paths) - _MOST_FILES} more"] if len(paths) > _MOST_FILES else []
    return as_text("\n".join([*paths[:_MOST_FILES], *more]))


def shown_patch(changes: Sequence[Change]) -> str:
    text = joined(changes)
    if holds_credential(text):
        return "It is not shown: around it is something that looks like a credential."
    if len(text) > _LONGEST_PATCH:
        return "It is too long to be shown here. AMP has it as the patch of the run."
    return as_text(text)


def shown_checks(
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
