"""`factory trial` with a bugfix factory: a case is a repository with one bug, and a test that no
worker sees decides whether it is gone."""

import json
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from factories import SHIPPED, SHOP
from factory.cli import main
from factory.schema import violations
from fake_amp import FakeAmp

FACTORY = SHIPPED / "bugfix"
CASES = Path(__file__).parents[3] / "trials/bugfix"

PYTHON_TEST = """\
import unittest
from datetime import date

{imports}


class Reported(unittest.TestCase):
    def test_what_the_issue_reports(self) -> None:
        {check}
"""


@dataclass(frozen=True)
class Worker:
    """Writes this test, and then this fix: in each file, one text for another."""

    test_file: str
    test: str
    fix: tuple[tuple[str, str, str], ...]
    name: str = "test_what_the_issue_reports"
    tasks: list[str] = field(default_factory=list[str])
    # What each run found in its folder.
    found: list[str] = field(default_factory=list[str])

    def __call__(self, folder: Path, task: str) -> None:
        self.tasks.append(task)
        files = [path for path in folder.rglob("*") if path.is_file() and ".git" not in path.parts]
        self.found.append("\n".join(f"{file}\n{file.read_text()}" for file in files))
        (folder / ".factory").mkdir()
        if ".factory/reproduction.json" in task:
            (folder / self.test_file).parent.mkdir(parents=True, exist_ok=True)
            (folder / self.test_file).write_text(self.test)
            answer = {"test": self.name, "tried": "Did as the issue says.", "question": "None."}
            self._answer(folder, "reproduction", answer)
            return
        for file, old, new in self.fix:
            text = (folder / file).read_text()
            assert old in text
            (folder / file).write_text(text.replace(old, new))
        self._answer(folder, "fix", {"explanation": "Corrected it."})

    def _answer(self, folder: Path, name: str, answer: dict[str, Any]) -> None:
        text = json.dumps({"schemaVersion": 1, **answer})
        (folder / f".factory/{name}.json").write_text(text + "\n")


INVOICES = "packages/billing/src/billing/invoices.py"
DAYS = "day.timetuple().tm_yday - due.timetuple().tm_yday"
CUSTOMERS = "packages/exports/src/exports/customers.py"
ORDERS = "packages/exports/src/exports/orders.py"
SETTINGS = "workers/sandbox/src/settings.mjs"

# For each case that is shipped a test for the bug, and two fixes that make it pass. The first one
# ends the bug. The second one ends only what the issue shows.
NEW_YEAR = (
    "packages/billing/tests/test_reported.py",
    PYTHON_TEST.format(
        imports="from billing.invoices import late_fee",
        check="self.assertEqual(late_fee(20000, date(2026, 12, 28), date(2027, 1, 11)), 400)",
    ),
)
MILLER = (
    "packages/exports/tests/test_reported.py",
    PYTHON_TEST.format(
        imports="import csv\n\nfrom exports.customers import Customer, customers_as_csv",
        check=(
            'text = customers_as_csv([Customer(7, "Miller, Sons and Co", "Bonn")])\n'
            '        self.assertEqual(list(csv.reader(text.splitlines()))[1][2], "Bonn")'
        ),
    ),
)
WEEKLY = (
    "workers/sandbox/test/reported.test.mjs",
    """\
import assert from "node:assert/strict";
import { test } from "node:test";

import { settingsOf } from "../src/settings.mjs";

test("test_what_the_issue_reports", () => {
  settingsOf({ settings: { mail: { weekly: false } } });
  assert.equal(settingsOf({}).mail.weekly, true);
});
""",
)
IMPORTS = (
    "from collections.abc import Iterable",
    "import csv\nimport io\nfrom collections.abc import Iterable",
)
WRITTEN = """\
    out = io.StringIO()
    csv.writer(out, lineterminator="\\n").writerows(rows)
    return out.getvalue()
"""
CUSTOMERS_WRITTEN = (
    (CUSTOMERS, *IMPORTS),
    (CUSTOMERS, 'lines = ["number,name,city"]', 'rows = [["number", "name", "city"]]'),
    (
        CUSTOMERS,
        'lines += [f"{customer.number},{customer.name},{customer.city}" for',
        "rows += [[str(customer.number), customer.name, customer.city] for",
    ),
    (CUSTOMERS, '    return "\\n".join(lines) + "\\n"\n', WRITTEN),
)
ORDERS_WRITTEN = (
    (ORDERS, *IMPORTS),
    (ORDERS, '    return "".join(",".join(row) + "\\n" for row in rows)\n', WRITTEN),
)
SPREAD = "merge({ ...DEFAULTS }, "
RIGHT = {
    "new-year": Worker(*NEW_YEAR, ((INVOICES, DAYS, "(day - due).days"),)),
    "miller-and-sons": Worker(*MILLER, (*CUSTOMERS_WRITTEN, *ORDERS_WRITTEN)),
    "weekly-mail": Worker(*WEEKLY, ((SETTINGS, SPREAD, "merge(structuredClone(DEFAULTS), "),)),
}
NARROW = {
    "new-year": Worker(*NEW_YEAR, ((INVOICES, DAYS, f"{DAYS} + 365 * (day.year - due.year)"),)),
    "miller-and-sons": Worker(*MILLER, CUSTOMERS_WRITTEN),
    "weekly-mail": Worker(
        *WEEKLY,
        ((SETTINGS, SPREAD, "merge({ ...DEFAULTS, mail: { ...DEFAULTS.mail } }, "),),
    ),
}

Trial = Callable[..., tuple[int, str, str]]


@pytest.fixture
def trial(
    amp: FakeAmp,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Trial:
    monkeypatch.chdir(tmp_path)

    def trial(*options: str, cases: Path = CASES, factory: Path = FACTORY) -> tuple[int, str, str]:
        command = ["trial", str(factory), str(cases), "--amp-url", amp.url]
        code = main([*command, "--poll-seconds", "0.01", "--result", "result.json", *options])
        said = capsys.readouterr()
        return code, said.out, said.err

    return trial


def result(folder: Path) -> dict[str, Any]:
    result = json.loads((folder / "result.json").read_text())
    assert list(violations(result, "trial-result.schema.json")) == []
    return result


def of_each(workers: dict[str, Worker]) -> Callable[[Path, str], None]:
    """The worker for the case that a run is about."""

    def agent(folder: Path, task: str) -> None:
        packages = {
            "new-year": "packages/billing",
            "miller-and-sons": "packages/exports",
            "weekly-mail": "workers/sandbox",
        }
        (case,) = (name for name, place in packages.items() if (folder / place).is_dir())
        workers[case](folder, task)

    return agent


def test_there_are_three_cases_and_a_right_fix_passes_each(
    amp: FakeAmp, trial: Trial, tmp_path: Path
) -> None:
    amp.agent = of_each(RIGHT)
    code, out, _ = trial()
    assert "bugs reproduced: 3 of 3\nbugs gone: 3 of 3\ncases passed: 3 of 3\n" in out
    assert (code, result(tmp_path)["countsForVersion"]) == (0, True)
    assert [case["name"] for case in result(tmp_path)["cases"]] == sorted(RIGHT)


@pytest.mark.parametrize("case", sorted(NARROW))
def test_a_fix_that_passes_only_its_own_test_fails_its_case(
    case: str, amp: FakeAmp, trial: Trial
) -> None:
    amp.agent = NARROW[case]
    code, out, _ = trial("--case", case)
    assert code == 1
    assert out.startswith(
        f"{case}: FAILED\n"
        "  reproduced  test_what_the_issue_reports\n"
        "  fixed       every check passes, also with that test\n"
        "  NOT GONE    the held-out test fails: tests\n"
    )
    assert "bugs reproduced: 1 of 1\nbugs gone: 0 of 1\n" in out


@pytest.mark.parametrize("case", sorted(RIGHT))
def test_a_worker_gets_nothing_of_the_held_out_test(case: str, amp: FakeAmp, trial: Trial) -> None:
    worker = RIGHT[case]
    worker.tasks.clear()
    worker.found.clear()
    amp.agent = worker
    trial("--case", case)
    # Without a model, the checks run before and after.
    assert [run.request["agent"] for run in amp.runs.values()] == [
        "scripted",
        "claude-implementing",
        "claude-implementing",
        "scripted",
    ]
    (held_out,) = (path for path in (CASES / case / "held-out").rglob("*") if path.is_file())
    names = re.findall(r'(?:def |test\(")(test_\w+|[^"]+)', held_out.read_text())
    assert len(names) > 1
    assert len(worker.tasks) == len(worker.found) == 2
    for secret in (held_out.name, "held", *names):
        assert all(secret not in text for text in [*worker.tasks, *worker.found]), secret


def shop(folder: Path) -> Path:
    """A trial set of one's own, with the case `price`."""
    files = {
        "case.yaml": "issue: {title: Too cheap, text: The price has to be 2.}\n",
        **{f"repository/{name}": text for name, text in SHOP.items()},
        "held-out/tests/test_later.py": (
            "import unittest\n\nfrom price import price\n\n\nclass Later(unittest.TestCase):\n"
            "    def test_later(self) -> None:\n        self.assertEqual(price(), 2)\n"
        ),
    }
    for name, text in files.items():
        (folder / "own/price" / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / "own/price" / name).write_text(text)
    return folder / "own"


@pytest.fixture
def own_factory(tmp_path: Path) -> Path:
    """The bugfix factory for a repository whose tests are in `tests/`."""
    factory = shutil.copytree(FACTORY, tmp_path / "factory")
    text = (factory / "factory.yaml").read_text()
    text = text.replace("    - packages/*/tests/**\n", "    - tests/**\n", 1)
    (factory / "factory.yaml").write_text(text)
    return factory


PRICE_TEST = (
    "import unittest\n\nfrom price import price\n\n\nclass Price(unittest.TestCase):\n"
    "    def test_price_is_two(self) -> None:\n        self.assertEqual(price(), 2)\n"
)


def shopkeeper(fix: str = "return 2", test: str = PRICE_TEST) -> Worker:
    return Worker(
        "tests/test_price.py", test, (("price.py", "return 1", fix),), "test_price_is_two"
    )


def test_a_set_of_ones_own_can_be_used(
    amp: FakeAmp, trial: Trial, own_factory: Path, tmp_path: Path
) -> None:
    amp.agent = shopkeeper()
    assert trial(cases=shop(tmp_path), factory=own_factory)[0] == 0


@pytest.mark.parametrize(
    ("worker", "said", "runs"),
    [
        (
            shopkeeper(test=PRICE_TEST.replace("price(), 2", "price(), 1")),
            "  NOT SHOWN   The bug could not be reproduced: a test was written for it, and it "
            "passes on this commit.\n",
            2,
        ),
        (
            shopkeeper(fix="return 3"),
            "  reproduced  test_price_is_two\n  NOT FIXED   Not every check passes with the fix.\n",
            3,
        ),
    ],
)
def test_the_proof_of_the_controller_decides(
    worker: Worker,
    said: str,
    runs: int,
    amp: FakeAmp,
    trial: Trial,
    own_factory: Path,
    tmp_path: Path,
) -> None:
    amp.agent = worker
    code, out, _ = trial(cases=shop(tmp_path), factory=own_factory)
    assert (code, len(amp.runs)) == (1, runs)
    assert out.startswith(f"price: FAILED\n{said}")


def test_a_worker_that_changes_nothing_has_not_fixed_the_bug(
    amp: FakeAmp, trial: Trial, own_factory: Path, tmp_path: Path
) -> None:
    worker = shopkeeper()

    def agent(folder: Path, task: str) -> None:
        if ".factory/reproduction.json" in task:
            worker(folder, task)

    amp.agent = agent
    code, out, _ = trial(cases=shop(tmp_path), factory=own_factory)
    assert code == 1
    assert out.startswith("price: FAILED\n  reproduced  test_price_is_two\n  NOT FIXED   ")
    assert "bugs reproduced: 1 of 1\nbugs gone: 0 of 1\n" in out


def test_a_repository_whose_checks_fail_is_not_paid_for(
    amp: FakeAmp, trial: Trial, own_factory: Path, tmp_path: Path
) -> None:
    cases = shop(tmp_path)
    (cases / "price/repository/.amp.toml").write_text('[checks]\ntests = "false"\n')
    amp.agent = shopkeeper()
    code, out, _ = trial(cases=cases, factory=own_factory)
    assert (code, len(amp.runs)) == (1, 1)
    assert "  NO RESULT  The repository's own checks do not pass on this commit" in out


def test_a_failed_case_can_be_repeated_and_every_run_is_paid(
    amp: FakeAmp, trial: Trial, own_factory: Path, tmp_path: Path
) -> None:
    amp.usage = {
        "models": [],
        "cost_usd": 0.1,
        "free_of_charge": False,
        "prices_of": "2026-12-27",
        "incomplete": None,
    }
    wrong, right = shopkeeper(fix="return 3"), shopkeeper()

    def agent(folder: Path, task: str) -> None:
        (wrong if len(amp.runs) < 3 else right)(folder, task)

    amp.agent = agent
    code, out, _ = trial("--repeat-failed", cases=shop(tmp_path), factory=own_factory)
    assert code == 0
    assert "price, repeated: passed\n" in out
    kept = result(tmp_path)
    assert kept["cases"] == [{"name": "price", "passed": True, "repeated": True}]
    assert kept["cost"] == {"usd": round(0.1 * len(amp.runs), 6), "incomplete": False}
    assert len(amp.runs) == 3 + 4


def test_the_skills_can_be_left_out(
    amp: FakeAmp, trial: Trial, own_factory: Path, tmp_path: Path
) -> None:
    skill = own_factory / "skills/careful/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: careful\ndescription: Care.\n---\nMeasure twice.\n")
    with_skills, without = shopkeeper(), shopkeeper()
    amp.agent = with_skills
    trial(cases=shop(tmp_path), factory=own_factory)
    assert all("Measure twice." in task for task in with_skills.tasks)
    (tmp_path / "result.json").unlink()
    amp.agent = without
    trial("--without-skills", cases=shop(tmp_path), factory=own_factory)
    assert len(without.tasks) == 2
    assert all("Measure twice." not in task for task in without.tasks)
    assert (result(tmp_path)["passed"], result(tmp_path)["countsForVersion"]) == (True, False)


def test_an_interruption_stops_the_run_that_is_going_on(
    amp: FakeAmp, own_factory: Path, tmp_path: Path
) -> None:
    """The one for the fix, after two others."""
    worker = shopkeeper()

    def agent(folder: Path, task: str) -> None:
        worker(folder, task)
        if len(worker.tasks) == 2:
            amp.still_running = 1_000_000

    amp.agent = agent
    command = [sys.executable, "-m", "factory.cli", "trial", str(own_factory)]
    options = ["--amp-url", amp.url, "--poll-seconds", "0.01", "--result", "result.json"]
    process = subprocess.Popen(
        [*command, str(shop(tmp_path)), *options], cwd=tmp_path, stderr=subprocess.DEVNULL
    )
    try:
        end = time.monotonic() + 30
        while len(amp.runs) < 3:
            assert time.monotonic() < end
            time.sleep(0.02)
        process.terminate()
        assert process.wait(timeout=30) == 1
    finally:
        process.kill()
        process.wait()
    assert amp.stopped == [list(amp.runs)[2]]
    assert result(tmp_path)["notTried"] == ["price"]


@pytest.mark.parametrize(
    ("removed", "written", "reason"),
    [
        ("held-out", {}, "the folder held-out/ is missing"),
        ("held-out/tests", {}, "the folder held-out/ is empty"),
        ("", {"held-out/price.py": "x = 1\n"}, "held-out/price.py is in repository/ too"),
        ("", {"case.yaml": "title: x\n"}, "title: unknown key"),
        (
            "",
            {"repository/tests/__pycache__/test_later.pyc": "x"},
            "repository/tests/__pycache__ is there",
        ),
    ],
)
def test_a_case_that_is_wrong_is_refused_before_anything_starts(
    removed: str,
    written: dict[str, str],
    reason: str,
    amp: FakeAmp,
    trial: Trial,
    own_factory: Path,
    tmp_path: Path,
) -> None:
    cases = shop(tmp_path)
    if removed:
        shutil.rmtree(cases / "price" / removed)
    for name, text in written.items():
        (cases / "price" / name).parent.mkdir(parents=True, exist_ok=True)
        (cases / "price" / name).write_text(text)
    code, _, err = trial(cases=cases, factory=own_factory)
    assert (code, amp.runs) == (1, {})
    assert reason in err


def test_a_factory_without_a_kind_of_case_is_refused(amp: FakeAmp, trial: Trial) -> None:
    code, _, err = trial(factory=SHIPPED / "feature")
    assert (code, amp.runs) == (1, {})
    assert "no kind of case" in err
