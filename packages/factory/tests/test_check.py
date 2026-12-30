"""`factory check <directory>`: a factory directory goes in, accepted or refused comes out."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import factory
import pytest
from factory.cli import main

EXAMPLES = Path(__file__).parent / "examples"


def check(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory.cli", "check", str(directory)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def bugfix(tmp_path: Path) -> Path:
    """A copy of the valid bugfix example, for a test to break."""
    return shutil.copytree(EXAMPLES / "bugfix", tmp_path / "bugfix")


def edit(file: Path, old: str, new: str) -> None:
    text = file.read_text()
    assert text.count(old) == 1, f"{old!r} is in {file.name} {text.count(old)} times"
    file.write_text(text.replace(old, new))


def refusal(directory: Path) -> list[str]:
    """The reasons the command gives, one per line, after it refused the directory."""
    result = check(directory)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
    first, *reasons = result.stderr.splitlines()
    assert first == f"{directory}: refused"
    assert reasons
    return [reason.strip() for reason in reasons]


@pytest.mark.parametrize("example", ["review", "bugfix"])
def test_a_valid_directory_is_accepted(example: str) -> None:
    result = check(EXAMPLES / example)
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout.splitlines()[0] == f"{EXAMPLES / example}: accepted"


def test_an_accepted_directory_is_summed_up() -> None:
    first, name, fingerprint, *others = check(EXAMPLES / "bugfix").stdout.splitlines()
    assert (first, name) == (f"{EXAMPLES / 'bugfix'}: accepted", "  name: Example bugfix factory")
    assert fingerprint.startswith("  fingerprint: ")
    assert others == [
        "  repositories: acme/shop",
        "  foreman: foreman",
        "  workers: foreman, implementer",
        "  stages: reproduce (proof: reproduced), fix (proof: fixed), review (proof: reviewed), "
        "rework (proof: fixed)",
        "  automations: issue-released",
    ]


def test_a_key_that_the_open_factory_spec_does_not_know_is_refused(bugfix: Path) -> None:
    edit(bugfix / "factory.yaml", "codeForges:", "codeForge:")
    assert refusal(bugfix) == ["factory.yaml: codeForge: unknown key"]


def test_every_reason_is_given_at_once(bugfix: Path) -> None:
    edit(bugfix / "factory.yaml", '"0.2.0"', '"0.1"')
    edit(bugfix / "workers/foreman/worker.md", "workerRole: foreman", "workerRole: boss")
    reasons = refusal(bugfix)
    assert "factory.yaml: schemaVersion: '0.2.0' was expected" in reasons
    assert any(r.startswith("workers/foreman/worker.md: workerRole: 'boss'") for r in reasons)


# --- Parts of the Open Factory Spec that the factory does not support --------------------------


@pytest.mark.parametrize(
    ("file", "part"),
    [
        ("runners/linux.yaml", "runners"),
        ("scorers/quality/scorer.md", "scorers"),
        ("benchmarks/core/suite.yaml", "benchmarks"),
        ("webhooks/pager.yaml", "webhooks"),
        ("imports/shared.yaml", "imports"),
        ("routers/@shared/cheap.yaml", "routers"),
    ],
)
def test_an_unsupported_directory_is_refused_by_name(bugfix: Path, file: str, part: str) -> None:
    (bugfix / file).parent.mkdir(parents=True)
    (bugfix / file).write_text("anything\n")
    (reason,) = refusal(bugfix)
    assert reason.startswith(f"{part}/: not supported: ")


FACTORY, WORKER, AUTOMATION = (
    "factory.yaml",
    "workers/implementer/worker.md",
    "automations/issue-released/automation.md",
)
MCP = "{docs: {url: 'https://example.com'}}"


@pytest.mark.parametrize(
    ("file", "at", "lines", "part"),
    [
        (FACTORY, "name: Ex", "extends: shared/base", "extends"),
        (FACTORY, "name: Ex", "secrets: [TOKEN]", "secrets"),
        (FACTORY, "name: Ex", f"mcpServers: {MCP}", "mcpServers"),
        (FACTORY, "name: Ex", "hooks: []", "hooks"),
        (FACTORY, "name: Ex", "networkPolicy: {}", "networkPolicy"),
        (FACTORY, "name: Ex", "cloudProviders: {}", "cloudProviders"),
        (FACTORY, "name: Ex", "integrations: [{type: slack}]", "integrations"),
        (FACTORY, "name: Ex", "scorerDefaults: {}", "scorerDefaults"),
        (FACTORY, "name: Ex", "x-warp: {}", "x-warp"),
        (FACTORY, "  model: claude", "  runner: linux", "workerDefaults.runner"),
        (FACTORY, "  model: claude", "  secrets: [TOKEN]", "workerDefaults.secrets"),
        (FACTORY, "  model: claude", f"  mcpServers: {MCP}", "workerDefaults.mcpServers"),
        (FACTORY, "  model: claude", "  hooks: []", "workerDefaults.hooks"),
        (FACTORY, "  model: claude", "  x-amp: {agent: a}", "workerDefaults.x-amp"),
        (FACTORY, "    name: shop", "    deferred: true", "repositories.0.deferred"),
        (
            FACTORY,
            "      prompt: Fix the bug.",
            "      gates: {ok: {prompt: 'Ok?', outputs: yes or no}}",
            "blueprint.stages.fix.gates",
        ),
        (WORKER, "workerRole:", "runner: linux", "runner"),
        (WORKER, "workerRole:", "runner: null", "runner"),
        (WORKER, "workerRole:", "secrets: [TOKEN]", "secrets"),
        (WORKER, "workerRole:", f"mcpServers: {MCP}", "mcpServers"),
        (WORKER, "workerRole:", "hooks: []", "hooks"),
        (WORKER, "workerRole:", "networkPolicy: {}", "networkPolicy"),
        (WORKER, "workerRole:", "extends: warp/core/task-worker@1.0.0", "extends"),
        (WORKER, "workerRole:", "requiredRepos: [{owner: acme, name: shop}]", "requiredRepos"),
        (WORKER, "workerRole:", "spawnableBy: []", "spawnableBy"),
        (AUTOMATION, "triggers:", "extends: shared/intake", "extends"),
        (AUTOMATION, "triggers:", "stage: fix", "stage"),
        (AUTOMATION, "triggers:", "model: claude-opus-5-6", "model"),
        (AUTOMATION, "triggers:", "harness: {model: claude-opus-5-6}", "harness"),
        (AUTOMATION, "triggers:", "runner: linux", "runner"),
        (AUTOMATION, "triggers:", "secrets: [TOKEN]", "secrets"),
        (AUTOMATION, "triggers:", f"mcpServers: {MCP}", "mcpServers"),
        (AUTOMATION, "triggers:", "requiredRepos: []", "requiredRepos"),
    ],
)
def test_an_unsupported_key_is_refused_by_name(
    bugfix: Path, file: str, at: str, lines: str, part: str
) -> None:
    edit(bugfix / file, at, f"{lines}\n{at}")
    (reason,) = refusal(bugfix)
    assert reason.startswith(f"{file}: {part}: not supported: ")


def test_a_harness_is_refused_by_name(bugfix: Path) -> None:
    edit(bugfix / WORKER, "model: claude-sonnet-5-6", "harness: {model: claude-sonnet-5-6}")
    (reason,) = refusal(bugfix)
    assert reason.startswith(f"{WORKER}: harness: not supported: ")


def test_the_deprecated_agent_defaults_are_refused_by_name(bugfix: Path) -> None:
    edit(bugfix / FACTORY, "workerDefaults:", "agentDefaults:")
    assert refusal(bugfix) == [
        "factory.yaml: agentDefaults: not supported: it is deprecated, use workerDefaults"
    ]


def test_a_shared_blueprint_is_refused_by_name(bugfix: Path) -> None:
    text = (bugfix / FACTORY).read_text()
    head = text[: text.index("blueprint:")]
    (bugfix / FACTORY).write_text(f"{head}blueprint:\n  extends: warp/core@^1\n")
    (reason,) = refusal(bugfix)
    assert reason.startswith("factory.yaml: blueprint.extends: not supported: ")


def test_nested_stages_are_refused_by_name(bugfix: Path) -> None:
    edit(
        bugfix / FACTORY,
        "      prompt: Fix the bug. Do not touch a test.\n",
        "      start: {to: inner}\n"
        "      stages: {inner: {worker: implementer, prompt: Fix, to: end}}\n",
    )
    reasons = refusal(bugfix)
    assert [reason.split(": not supported: ")[0] for reason in reasons] == [
        "factory.yaml: blueprint.stages.fix.start",
        "factory.yaml: blueprint.stages.fix.stages",
    ]


def test_another_code_host_is_refused_by_name(bugfix: Path) -> None:
    edit(bugfix / FACTORY, "codeForges: [github]", "codeForges: [github, gitlab]")
    edit(bugfix / FACTORY, "    name: shop", "    name: shop\n    codeForge: gitlab")
    assert refusal(bugfix) == [
        "factory.yaml: codeForges.1: not supported: 'gitlab', only github is",
        "factory.yaml: repositories.0.codeForge: not supported: 'gitlab', only github is",
    ]


@pytest.mark.parametrize(
    ("trigger", "reason"),
    [
        (
            "{provider: schedule, event: cron_fired, schedule: {cron: '@daily'}}",
            "triggers.0.provider: not supported: 'schedule', only github is",
        ),
        (
            "{provider: github, event: issue_created}",
            "triggers.0.event: not supported: 'issue_created', only issue_labeled, "
            "pull_request_labeled and pull_request_opened are",
        ),
        (
            "{provider: github, event: pull_request_opened, filter: {base_branches: [main]}}",
            "triggers.0.filter.base_branches: unknown key",
        ),
        (
            "{provider: github, event: pull_request_opened, filter: {labels: {all: [bug]}}}",
            "triggers.0.filter.labels: is not looked at: this starts work on the factory's own "
            "drafts only",
        ),
    ],
)
def test_an_unsupported_trigger_is_refused_by_name(bugfix: Path, trigger: str, reason: str) -> None:
    (bugfix / AUTOMATION).write_text(f"---\ntriggers: [{trigger}]\n---\nGo.\n")
    assert refusal(bugfix) == [f"{AUTOMATION}: {reason}"]


# --- What x-amp has to say ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "old", "new", "reason"),
    [
        (FACTORY, "reworkRounds: 1", "reworkRounds: -1", "x-amp.limits.reworkRounds: -1 is less"),
        (FACTORY, "workItemsAtOnce: 2", "workItems: 2", "x-amp.limits.workItems: unknown key"),
        (
            FACTORY,
            "reworkRounds: 1",
            "dollarsPerWorkItem: 0",
            "x-amp.limits.dollarsPerWorkItem: 0 is less",
        ),
        (FACTORY, "reworkRounds: 1", "dollarsPerWorkItem: .nan", "line 12: the number is not a"),
        (FACTORY, "reworkRounds: 1", "dollarsPerWorkItem: .inf", "line 12: the number is not a"),
        (FACTORY, "deploy/**", "/etc/**", "x-amp.protectedPaths.0: '/etc/**' should not be valid"),
        (FACTORY, "deploy/**", "../x", "x-amp.protectedPaths.0: '../x' should not be valid"),
        (FACTORY, "proof: reproduced", "proof: trust-me", "blueprint.stages.reproduce.x-amp.proof"),
        (
            FACTORY,
            "      to: review\n      x-amp:\n        proof: fixed\n    review:",
            "      to: review\n    review:",
            "blueprint.stages.fix.x-amp: is missing",
        ),
        (WORKER, "x-amp:\n  agent: claude-implementing\n", "", "x-amp: is missing"),
        (WORKER, "agent: claude-implementing", "agent: ''", "x-amp.agent: '' does not match"),
    ],
)
def test_the_extension_has_a_schema_of_its_own(
    bugfix: Path, file: str, old: str, new: str, reason: str
) -> None:
    edit(bugfix / file, old, new)
    (given,) = refusal(bugfix)
    assert given.startswith(f"{file}: {reason}")


def test_an_extension_inside_x_amp_or_a_filter_is_refused(bugfix: Path) -> None:
    edit(bugfix / FACTORY, "x-amp:\n  limits:", "x-amp:\n  x-more: 1\n  limits:")
    edit(bugfix / FACTORY, "      worker: foreman", "      worker: foreman\n      x-b: 1")
    edit(bugfix / FACTORY, "    to: reproduce", "    to: reproduce\n    x-amp: {}")
    edit(bugfix / AUTOMATION, "    filter:", "    filter:\n      x-c: 1")
    edit(bugfix / AUTOMATION, "triggers:", "x-amp: {}\ntriggers:")
    extension = "not supported: the only extension is x-amp"
    misplaced = "not supported: x-amp belongs to a factory, a stage or a worker"
    assert set(refusal(bugfix)) == {
        "factory.yaml: x-amp.x-more: unknown key",
        f"factory.yaml: blueprint.stages.review.x-b: {extension}",
        f"factory.yaml: blueprint.start.x-amp: {misplaced}",
        f"{AUTOMATION}: triggers.0.filter.x-c: {extension}",
        f"{AUTOMATION}: triggers.0.filter.x-c: unknown key",
        f"{AUTOMATION}: x-amp: {misplaced}",
    }


# --- Files -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "file",
    [
        "notes.txt",
        "workers/implementer/notes.md",
        "skills/loose.md",
        "skills/no-skill/notes.md",
        "automations/issue-released/more.md",
        "stages/forgotten.md",
    ],
)
def test_a_file_that_nothing_uses_is_refused(bugfix: Path, file: str) -> None:
    (bugfix / file).parent.mkdir(parents=True, exist_ok=True)
    (bugfix / file).write_text("text\n")
    assert refusal(bugfix) == [f"{file}: nothing in the factory uses this file"]


def test_a_skill_may_have_any_further_files(bugfix: Path) -> None:
    skill = bugfix / "workers/implementer/skills/small-changes"
    for name, content in {
        "notes.md": b"text\n",
        "scripts/run.sh": b"#!/bin/sh\n",
        "scripts/data/table.bin": b"\0\xff",
        "empty": b"",
        "example/SKILL.md": b"No frontmatter: it is not the skill's own.\n",
    }.items():
        (skill / name).parent.mkdir(parents=True, exist_ok=True)
        (skill / name).write_bytes(content)
    assert check(bugfix).returncode == 0
    (skill / "scripts/linked.sh").symlink_to("run.sh")
    assert refusal(bugfix) == [
        "workers/implementer/skills/small-changes/scripts/linked.sh: "
        "symbolic links are not followed"
    ]


@pytest.mark.parametrize("key", ["disable-model-invocation", "allowed-tools", "compatibility"])
def test_a_field_that_a_skill_cannot_have_is_refused_by_name(bugfix: Path, key: str) -> None:
    skill = "workers/implementer/skills/small-changes/SKILL.md"
    edit(bugfix / skill, "name: small", f"{key}: anything\nname: small")
    assert refusal(bugfix) == [f"{skill}: {key}: unknown key"]


def test_a_readme_for_people_is_allowed(bugfix: Path) -> None:
    (bugfix / "README.md").write_text("# What this factory is for\n")
    assert check(bugfix).returncode == 0


def test_symbolic_links_are_refused_and_not_followed(bugfix: Path, tmp_path: Path) -> None:
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside/worker.md").write_text("secret that must not be read")
    (bugfix / "workers/linked").symlink_to(tmp_path / "outside")
    (bugfix / "workers/foreman/worker.md").unlink()
    (bugfix / "workers/foreman/worker.md").symlink_to(tmp_path / "outside/worker.md")
    assert {r for r in refusal(bugfix) if "symbolic" in r} == {
        "workers/foreman/worker.md: symbolic links are not followed",
        "workers/linked: symbolic links are not followed",
    }


def test_a_missing_factory_yaml_is_named(bugfix: Path) -> None:
    (bugfix / FACTORY).unlink()
    assert "factory.yaml: is missing" in refusal(bugfix)


def test_a_worker_and_an_automation_need_their_file(bugfix: Path) -> None:
    (bugfix / WORKER).unlink()
    (bugfix / AUTOMATION).rename(bugfix / "automations/issue-released/auto.md")
    reasons = refusal(bugfix)
    assert f"{WORKER}: is missing" in reasons
    assert f"{AUTOMATION}: is missing" in reasons


def test_a_path_that_is_no_directory_is_refused(bugfix: Path) -> None:
    assert refusal(bugfix / "nowhere") == ["is not a directory"]


@pytest.mark.parametrize(
    ("file", "content", "reason"),
    [
        (FACTORY, b"name: a\nname: b\n", "line 2: the key 'name' is there twice"),
        (FACTORY, '"\\ud83d\\ude42": 1\n"\U0001f642": 2\n'.encode(), "line 2: the key"),
        (FACTORY, b"a: &x 1\nb: *x\n", "line 2: YAML aliases are not supported"),
        (FACTORY, b"on: 1\n", "line 1: a key must be text, not 'on': put it in quotes"),
        (FACTORY, b"name: [\n", "line 2: "),
        (FACTORY, b"day: 2026-13-45\n", "not valid YAML: month must be in 1..12"),
        (FACTORY, b"a: 1\n---\nb: 2\n", "line 2: "),
        (FACTORY, b"[" * 5000, "nested too deeply"),
        (FACTORY, b"- a\n", "must be a YAML mapping"),
        (FACTORY, b"", "must be a YAML mapping"),
        (FACTORY, b"name: \xff\n", "not UTF-8 text"),
        (WORKER, b"You fix bugs.\n", "does not begin with frontmatter: the first line must be ---"),
        (WORKER, b"---\nmodel: a\n", "the frontmatter has no closing ---"),
        (WORKER, b"---\r\na: 1\r\na: 2\r\n---\r\n", "line 3: the key 'a' is there twice"),
    ],
)
def test_a_file_that_cannot_be_read_is_refused(
    bugfix: Path, file: str, content: bytes, reason: str
) -> None:
    (bugfix / file).write_bytes(content)
    assert any(given.startswith(f"{file}: {reason}") for given in refusal(bugfix))


def test_text_from_a_file_stays_on_its_line(bugfix: Path) -> None:
    edit(bugfix / FACTORY, "name: Ex", '"bad\\n::error::key\\e[2J": 1\nname: Ex')
    assert refusal(bugfix) == ["factory.yaml: bad\\n::error::key\\x1b[2J: unknown key"]


# --- How the files fit together ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "old", "new", "reasons"),
    [
        (
            WORKER,
            "workerRole: implement",
            "workerRole: foreman",
            ["workers/: exactly one worker must be the foreman, not 2 (foreman, implementer)"],
        ),
        (
            "workers/foreman/worker.md",
            "workerRole: foreman",
            "workerRole: review",
            ["workers/: exactly one worker must be the foreman, not 0"],
        ),
        (
            FACTORY,
            "blueprint:\n  worker: foreman",
            "blueprint:\n  worker: implementer",
            ["factory.yaml: blueprint.worker: must be the foreman, 'foreman'"],
        ),
        (
            FACTORY,
            "    fix:\n      worker: implementer",
            "    fix:\n      worker: nobody",
            ["factory.yaml: blueprint.stages.fix.worker: there is no worker 'nobody'"],
        ),
        (
            FACTORY,
            "    to: reproduce",
            "    to: end",
            ["factory.yaml: blueprint.start.to: there is no stage 'end'"],
        ),
        (
            FACTORY,
            "        - stage: fix",
            "        - stage: ship",
            ["factory.yaml: blueprint.stages.reproduce.to.0.stage: there is no stage 'ship'"],
        ),
        (
            FACTORY,
            "        - stage: fix\n"
            "          when: The new test fails because of the reported bug.\n"
            "        - stage: end\n",
            "        - stage: reproduce\n",
            ["factory.yaml: blueprint: end cannot be reached from start"],
        ),
        (
            FACTORY,
            "file: stages/reproduce.md",
            "file: stages/../../outside.md",
            [
                "factory.yaml: blueprint.stages.reproduce.prompt.file: "
                "'stages/../../outside.md' is not a prompt file in this directory",
                "stages/reproduce.md: nothing in the factory uses this file",
            ],
        ),
        (
            FACTORY,
            "workerDefaults:\n  model: claude-opus-5-6",
            "workerDefaults: {}",
            ["workers/foreman/worker.md: model: is missing, here and in workerDefaults"],
        ),
        (
            FACTORY,
            '  testPaths: ["tests/**", "packages/*/tests/**"]\n',
            "",
            [
                "factory.yaml: x-amp.testPaths: is missing, "
                "and the stages reproduce, fix and rework need it for their proof"
            ],
        ),
        (
            AUTOMATION,
            "triggers:",
            "worker: implementer\ntriggers:",
            [f"{AUTOMATION}: worker: must be the foreman, 'foreman'"],
        ),
        (
            AUTOMATION,
            "repos: [acme/shop]",
            "repos: [acme/bank]",
            [
                f"{AUTOMATION}: triggers.0.filter.repos.0: "
                "'acme/bank' is not a repository of factory.yaml"
            ],
        ),
        (
            AUTOMATION,
            "      labels:\n        all: [bug, ready-for-factory]\n",
            "",
            [
                f"{AUTOMATION}: triggers.0.filter.labels: "
                "is missing: without it any label would start work"
            ],
        ),
        (
            "workers/implementer/skills/small-changes/SKILL.md",
            "name: small-changes",
            "name: big-changes",
            [
                "workers/implementer/skills/small-changes/SKILL.md: name: "
                "must be the name of its directory, 'small-changes'"
            ],
        ),
    ],
)
def test_files_that_do_not_fit_together_are_refused(
    bugfix: Path, file: str, old: str, new: str, reasons: list[str]
) -> None:
    edit(bugfix / file, old, new)
    assert refusal(bugfix) == reasons


def test_a_prompt_file_must_say_something(bugfix: Path) -> None:
    (bugfix / "stages/reproduce.md").write_text(" \n")
    assert refusal(bugfix) == ["stages/reproduce.md: is empty"]


def test_an_automation_may_name_the_foreman(bugfix: Path) -> None:
    edit(bugfix / AUTOMATION, "triggers:", "worker: foreman\ntriggers:")
    assert check(bugfix).returncode == 0


def test_a_task_that_amp_could_not_take_is_refused(bugfix: Path) -> None:
    """AMP takes 64 KiB of task text; prompt, stage and skills are all in it."""
    skill = bugfix / "workers/implementer/skills/small-changes/SKILL.md"
    with skill.open("a") as file:
        file.write("é" * 32 * 1024)
    (reason,) = refusal(bugfix)
    assert reason.startswith("workers/implementer/worker.md: its prompt, its skills and")
    assert "AMP takes 65536 as a task" in reason


def test_further_files_that_do_not_fit_into_a_task_are_refused(bugfix: Path) -> None:
    """They count as they are packed. Random bytes do not get smaller, repeated ones do."""
    data = bugfix / "workers/implementer/skills/small-changes/data"
    data.write_bytes(b"a" * 200 * 1024)
    assert check(bugfix).returncode == 0
    data.write_bytes(os.urandom(50 * 1024))
    (reason,) = refusal(bugfix)
    assert reason.startswith("workers/implementer/worker.md: its prompt, its skills and")
    assert "of them the packed files of its skills" in reason


def test_a_further_file_that_is_too_large_is_not_read(bugfix: Path) -> None:
    file = "workers/implementer/skills/small-changes/data"
    with (bugfix / file).open("wb") as data:
        data.truncate(1 << 40)
    assert refusal(bugfix) == [f"{file}: is larger than 1048576 bytes"]


def test_a_worker_s_own_skill_replaces_the_shared_one_of_the_same_name(bugfix: Path) -> None:
    shared = bugfix / "skills/small-changes/SKILL.md"
    shared.parent.mkdir(parents=True)
    long = "a" * 50 * 1024
    shared.write_text(f"---\nname: small-changes\ndescription: Long.\n---\n{long}\n")
    with (bugfix / "workers/implementer/skills/small-changes/SKILL.md").open("a") as file:
        file.write("b" * 10 * 1024)
    assert check(bugfix).returncode == 0


def test_the_check_starts_nothing_and_writes_nothing() -> None:
    """Python reports what a program does to an audit hook, before it does it."""
    watched = """
import sys

def hook(event, args):
    writes = event == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+")
    starts = event.split(".")[0] in {"socket", "subprocess", "shutil"}
    acts = event in {"os.system", "os.exec", "os.posix_spawn", "os.fork", "os.remove", "os.mkdir"}
    if writes or starts or acts:
        print("DID", event, args, file=sys.stderr)

sys.dont_write_bytecode = True
sys.addaudithook(hook)
from factory.cli import main
sys.exit(main(["check", sys.argv[1]]))
"""
    result = subprocess.run(
        [sys.executable, "-c", watched, str(EXAMPLES / "bugfix")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, "")


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("name: Example bugfix factory\n", "", "'name' is missing"),
        (
            "      to: review\n      x-amp:\n        proof: fixed\n    review",
            "      x-amp:\n        proof: fixed\n    review",
            "blueprint.stages.fix: 'to' is missing",
        ),
        ("prompt: Fix the bug. Do not touch a test.", "prompt: 5", "blueprint.stages.fix.prompt: "),
    ],
)
def test_a_document_that_breaks_the_published_schema_is_refused(
    bugfix: Path, old: str, new: str, reason: str
) -> None:
    edit(bugfix / FACTORY, old, new)
    assert any(given.startswith(f"{FACTORY}: {reason}") for given in refusal(bugfix))


def test_a_factory_without_a_blueprint_is_refused(bugfix: Path) -> None:
    text = (bugfix / FACTORY).read_text()
    (bugfix / FACTORY).write_text(text[: text.index("blueprint:")])
    assert refusal(bugfix) == ["factory.yaml: blueprint: is missing"]


# Every kind of mapping in the published schemas that a factory can use: the file, a line to put a
# further key before, how the command names the place, and the keys that are supported there.
MAPPINGS: dict[str, tuple[str, str, str, set[str]]] = {
    "factory": (
        FACTORY,
        "schemaVersion:",
        "",
        {"schemaVersion", "name", "description", "codeForges", "repositories", "workerDefaults"}
        | {"blueprint"},
    ),
    "factory/properties/repositories/items": (
        FACTORY,
        "    name: shop",
        "repositories.0.",
        {"owner", "name", "codeForge"},
    ),
    "factory/$defs/workerDefaults": (FACTORY, "  model: claude", "workerDefaults.", {"model"}),
    "factory/$defs/blueprint": (
        FACTORY,
        "  start:\n    to: reproduce",
        "blueprint.",
        {"worker", "start", "stages"},
    ),
    "factory/$defs/blueprintStart": (FACTORY, "    to: reproduce", "blueprint.start.", {"to"}),
    "factory/$defs/blueprintEdges/oneOf/1/items": (
        FACTORY,
        "          when: A finding",
        "blueprint.stages.review.to.0.",
        {"stage", "when"},
    ),
    "factory/$defs/blueprintStage": (
        FACTORY,
        "      prompt: Fix the bug.",
        "blueprint.stages.fix.",
        {"displayName", "description", "worker", "inputs", "outputs", "prompt", "to"},
    ),
    "factory/$defs/blueprintStage/properties/prompt/oneOf/1": (
        FACTORY,
        "        file: stages/",
        "blueprint.stages.reproduce.prompt.",
        {"file"},
    ),
    "worker": (WORKER, "workerRole:", "", {"description", "workerRole", "model"}),
    "automation": (AUTOMATION, "triggers:", "", {"displayName", "enabled", "worker", "triggers"}),
    "automation/$defs/trigger": (
        AUTOMATION,
        "    event:",
        "triggers.0.",
        {"provider", "event", "filter"},
    ),
}
# Mappings inside a part that is refused as a whole.
REFUSED_AS_A_WHOLE = {
    "factory/properties/integrations/items",
    "factory/properties/scorerDefaults",
    "factory/$defs/cloudProviders",
    "factory/$defs/cloudProviders/properties/gcp",
    "factory/$defs/cloudProviders/properties/aws",
    "factory/$defs/blueprintImportGateOverrides/additionalProperties/additionalProperties",
    "factory/$defs/blueprintGate",
    "automation/$defs/inlineSchedule",
    "common/$defs/sharedSourceRef",
    "common/$defs/sharedSettingsSourceRef",
    "common/$defs/promptParam/oneOf/1",
    "common/$defs/mcpServerEntry",
    "common/$defs/networkPolicy",
    "common/$defs/harnessAuth",
    "common/$defs/harnessCommon",
    "common/$defs/requiredRepos/items",
    "common/$defs/hookSource",
}


def published_mappings() -> dict[str, list[str]]:
    """The keys of every mapping in the schemas of the three documents and what they share."""
    found: dict[str, list[str]] = {}

    def walk(part: Any, place: str) -> None:
        if isinstance(part, dict):
            fields = cast("dict[str, Any]", part)
            if "additionalProperties" in fields and "properties" in fields:
                found[place] = list(fields["properties"])
            for key, value in fields.items():
                walk(value, f"{place}/{key}")
        elif isinstance(part, list):
            for number, item in enumerate(cast("list[Any]", part)):
                walk(item, f"{place}/{number}")

    schemas = Path(factory.__file__).parent / "schemas/open-factory-spec"
    for name in ("factory", "worker", "automation", "common"):
        walk(json.loads((schemas / f"{name}.schema.json").read_text()), name)
    return found


def test_every_published_mapping_is_known() -> None:
    """A newer Open Factory Spec cannot bring in a place that nobody decided on."""
    assert published_mappings().keys() == MAPPINGS.keys() | REFUSED_AS_A_WHOLE


@pytest.mark.parametrize(
    ("mapping", "key"),
    [
        (mapping, key)
        for mapping, (_, _, _, supported) in MAPPINGS.items()
        for key in published_mappings()[mapping]
        if key not in supported
    ],
)
def test_every_published_key_is_supported_or_refused(bugfix: Path, mapping: str, key: str) -> None:
    """A newer Open Factory Spec cannot bring in a key that is accepted and then ignored."""
    file, at, place, _ = MAPPINGS[mapping]
    indent = " " * (len(at) - len(at.lstrip()))
    edit(bugfix / file, at, f"{indent}{key}: null\n{at}")
    assert any(r.startswith(f"{file}: {place}{key}: not supported: ") for r in refusal(bugfix))


# --- Input that is made to do harm -------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("[a]: 1\n", "line 1: a key must be text"),
        ("name: !!bool '##[add-mask]acme'\n", "line 1: YAML tags are not supported"),
        ("name: !!map [a]\n", "line 1: YAML tags are not supported"),
        ("name: !!int ''\n", "line 1: YAML tags are not supported"),
        ("name: !own x\n", "line 1: YAML tags are not supported"),
        (f"name: {'1:' * 300}1.0\n", "not valid YAML: int too large to convert to float"),
        ('name: "\\ud800"\n', "line 1: holds half of a character"),
        (f"name: 0x{'f' * 6000}\n", "line 1: the number is too long"),
        (f"name: {'[' * 60}{']' * 60}\n", "nested too deeply"),
        ("#" * (1024 * 1024 + 1), "is larger than 1048576 bytes"),
    ],
)
def test_a_document_made_to_crash_the_command_is_refused(
    bugfix: Path, content: str, reason: str
) -> None:
    (bugfix / FACTORY).write_text(content)
    assert f"{FACTORY}: {reason}" in refusal(bugfix)


def test_a_large_file_that_nothing_uses_is_not_read(bugfix: Path) -> None:
    with (bugfix / "stages/large.md").open("wb") as file:
        file.truncate(1 << 40)
    assert refusal(bugfix) == ["stages/large.md: nothing in the factory uses this file"]


def test_directories_that_never_end_are_refused(bugfix: Path) -> None:
    (bugfix / "/".join(["stages", *"d" * 200])).mkdir(parents=True)
    assert refusal(bugfix) == [f"{'/'.join(['stages', *'d' * 10])}/: is nested too deeply"]


def test_what_cannot_be_read_is_refused(
    bugfix: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """In this process, because file modes do not stop a test that runs as root."""

    def refuse(self: Path, *_: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_bytes", refuse)
    assert main(["check", str(bugfix)]) == 1
    assert f"  {FACTORY}: cannot be read: Permission denied" in capsys.readouterr().err
    monkeypatch.setattr(Path, "iterdir", refuse)
    assert main(["check", str(bugfix)]) == 1
    assert "  cannot be read: Permission denied" in capsys.readouterr().err


def test_a_directory_that_cannot_be_entered_is_refused(
    bugfix: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lstat = Path.lstat

    def refuse(self: Path) -> os.stat_result:
        if self.parent.name == "stages":
            raise PermissionError(13, "Permission denied")
        return lstat(self)

    monkeypatch.setattr(Path, "lstat", refuse)
    assert main(["check", str(bugfix)]) == 1
    assert capsys.readouterr().err.splitlines()[1:] == [
        "  stages/: cannot be read: Permission denied"
    ]


def test_a_path_that_is_too_long_is_refused() -> None:
    assert refusal(Path("a" * 5000)) == ["cannot be read: File name too long"]


def test_a_character_in_two_halves_is_one_character(bugfix: Path) -> None:
    edit(bugfix / FACTORY, "name: Example bugfix factory", 'name: "\\ud83d\\ude42"')
    assert "  name: \U0001f642" in check(bugfix).stdout


def test_a_prompt_file_that_cannot_be_used_says_why(bugfix: Path) -> None:
    (bugfix / "stages/reproduce.md").write_text("a" * (1024 * 1024 + 1))
    assert refusal(bugfix) == ["stages/reproduce.md: is larger than 1048576 bytes"]


def test_the_readme_can_be_a_prompt(bugfix: Path) -> None:
    (bugfix / "stages/reproduce.md").rename(bugfix / "README.md")
    edit(bugfix / FACTORY, "file: stages/reproduce.md", "file: README.md")
    assert check(bugfix).returncode == 0


def test_text_from_a_directory_is_no_command_for_a_github_runner(bugfix: Path) -> None:
    (bugfix / "::error title=x::injected").write_text("")
    edit(bugfix / FACTORY, "name: Example", "name: '##[add-mask]acme'\nmore: Example")
    output = check(bugfix).stderr
    assert "injected" not in output  # the files do not get that far
    edit(bugfix / FACTORY, "\nmore: Example bugfix factory", "")
    assert refusal(bugfix) == [
        r"\x3a\x3aerror title=x::injected: nothing in the factory uses this file"
    ]
    (bugfix / "::error title=x::injected").unlink()
    assert r"name: #\x23[add-mask]acme" in check(bugfix).stdout
    odd = bugfix.rename(bugfix.parent / "a\n::error::b")
    assert check(odd).stdout.splitlines()[0].endswith(r"a\n::error::b: accepted")
    (odd / FACTORY).unlink()
    assert check(odd).stderr.splitlines()[0].endswith(r"a\n::error::b: refused")


# --- What would be accepted and then ignored ---------------------------------------------------


SHARED = "not supported: a factory is one directory, without shared components"


@pytest.mark.parametrize(
    ("file", "old", "new", "reasons"),
    [
        (
            FACTORY,
            "model: claude-opus-5-6",
            "model: router:shared/cheap",
            [f"{FACTORY}: workerDefaults.model: {SHARED}"],
        ),
        (
            WORKER,
            "model: claude-sonnet-5-6",
            "model: router:shared/cheap",
            [f"{WORKER}: model: {SHARED}"],
        ),
        (
            FACTORY,
            "    fix:\n      worker: implementer",
            "    fix:\n      worker: shared/implementer",
            [f"{FACTORY}: blueprint.stages.fix.worker: {SHARED}"],
        ),
        (
            FACTORY,
            "to: review\n      x-amp:\n        proof: fixed\n    review",
            "to: end\n      x-amp:\n        proof: fixed\n    review",
            [
                f"{FACTORY}: blueprint.stages.review: cannot be reached from start",
                f"{FACTORY}: blueprint.stages.rework: cannot be reached from start",
            ],
        ),
        (
            FACTORY,
            "proof: reproduced",
            "proof: none",
            [
                f"{FACTORY}: blueprint.stages.{stage}.x-amp.proof: "
                "'fixed' needs a stage with the proof 'reproduced' on every way to it"
                for stage in ("fix", "rework")
            ],
        ),
    ],
)
def test_what_would_be_ignored_is_refused(
    bugfix: Path, file: str, old: str, new: str, reasons: list[str]
) -> None:
    edit(bugfix / file, old, new)
    assert refusal(bugfix) == reasons


def test_a_worker_that_no_stage_uses_is_refused(bugfix: Path) -> None:
    shutil.copytree(bugfix / "workers/implementer", bugfix / "workers/idle")
    assert refusal(bugfix) == ["workers/idle/worker.md: no stage uses this worker"]


def test_a_shared_component_put_in_place_is_refused_by_name(bugfix: Path) -> None:
    skills = bugfix / "workers/implementer/skills"
    (skills / "small-changes").rename(skills / "@shared")
    (bugfix / "automations/issue-released").rename(bugfix / "automations/@shared")
    assert refusal(bugfix) == [
        f"automations/@shared/: {SHARED}",
        f"workers/implementer/skills/@shared/: {SHARED}",
    ]


@pytest.mark.parametrize("pattern", ["*", "*/*", "*/**", "**/*/*", "**/*.lock", "**/generated/**"])
def test_a_path_with_wildcards_is_accepted(bugfix: Path, pattern: str) -> None:
    edit(bugfix / FACTORY, "deploy/**", pattern)
    assert check(bugfix).returncode == 0


@pytest.mark.parametrize(
    "pattern", ["!deploy/**", "deploy/?", "**", "**/*", "**/**/*", "***", "a**", "a//b", "a\\nb"]
)
def test_a_path_that_would_not_protect_is_refused(bugfix: Path, pattern: str) -> None:
    edit(bugfix / FACTORY, "deploy/**", pattern)
    (reason,) = refusal(bugfix)
    assert reason.startswith(f"{FACTORY}: x-amp.protectedPaths.0: ")


def test_an_agent_name_is_one_word(bugfix: Path) -> None:
    edit(bugfix / WORKER, "agent: claude-implementing", 'agent: "claude-implementing\\n"')
    (reason,) = refusal(bugfix)
    assert reason.startswith(f"{WORKER}: x-amp.agent: ")


@pytest.mark.parametrize("file", ["workers/foreman/worker.md", AUTOMATION])
def test_the_foreman_and_the_automations_count_for_the_task(bugfix: Path, file: str) -> None:
    with (bugfix / file).open("a") as prompt:
        prompt.write("a" * 64 * 1024)
    reasons = refusal(bugfix)
    assert reasons[0].startswith("workers/foreman/worker.md: its prompt, its skills and")
