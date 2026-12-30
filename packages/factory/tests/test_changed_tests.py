"""The tests for a feature may change those that are there, where a criterion asks for it and in
the open. No test gets lost that way (docs/controller.md)."""

from pathlib import Path

import pytest
from factories import FEATURE_FILES, SHOP, Agent, Start, in_turn, specifies
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from test_specification import record, refused, said_about

SHOP_TESTS = SHOP["tests/test_shop.py"]
CHANGED = SHOP_TESTS.replace("        pass\n", "        self.assertTrue(True)\n")
RUST = """\
use shop::price;

/// Cents.
fn cents() -> u32 {
    100
}

#[test]
fn the_price_is_one() {
    assert_eq!(price(), cents());
}

#[tokio::test(start_paused = true)]
async fn the_shop_opens() {
    shop::open().await;
}
"""
FIRST = """\
#[test] // why
fn it_opens() {}

mod more {
    /// One.
    /// Two.
    /// Three.
    #[wasm_bindgen_test]
    fn it_closes() {}

    #[test]
    #[cfg(unix)]
    #[ignore = "slow"]
    #[should_panic]
    fn it_waits() {}
}
"""
TABLE = """\
  it.each([
    1,
    2,
    3,
  ])("sells %i","""
VITEST = """\
import { it } from "vitest";

describe("the shop", () => {
  it("opens", async () => {
    await open();
  });

  it.each([1, 2])("sells %i", (n) => {
    sell(n);
  });

  it.each([
    { days: 1 },
    { days: 2 },
    { days: 3 },
  ].filter(Boolean))("rents %i", (n) => {
    rent(n);
  });

  test.concurrent.for([
    ["bread", 1],
    ["milk", 2],
    ["eggs", 3],
  ])("buys %i", (n) => {
    buy(n);
  });

  test(
    'closes at "eight"',
    () => close(),
  );
});
"""
PYTEST = """\
import pytest


class TestShop:
    @pytest.mark.parametrize("n", [1, 2])
    def test_sells(self, n: int) -> None:
        assert n


async def test_opens() -> None:
    assert True


def helper() -> int:
    return 1
"""


MORE = {
    "tests/shop.rs": RUST,
    "tests/first.rs": FIRST,
    "tests/shop.test.ts": VITEST,
    "tests/test_more.py": PYTEST,
}


@pytest.fixture(autouse=True)
def shop(github: FakeGitHub) -> None:
    github.push_main({**SHOP, **MORE})


def changes(file: str, text: str) -> Agent:
    return specifies({**FEATURE_FILES, file: text}, changed=((file, 2),))


def test_a_changed_test_is_shown_with_the_criterion_that_asks_for_it(
    github: FakeGitHub, amp: FakeAmp, start: Start, state_dir: Path
) -> None:
    amp.agent = in_turn(changes("tests/test_shop.py", CHANGED))
    said = said_about(github, start, "ready-for-human")
    assert "The tests for this ticket are written" in said
    assert "**Tests that were there and are changed**" in said
    assert "tests/test_shop.py\n   for 2. Without one the price stays\n```" in said
    assert "-        pass\n+        self.assertTrue(True)" in said
    assert record(state_dir)["changedTests"] == [{"file": "tests/test_shop.py", "criterion": 2}]


@pytest.mark.parametrize(
    ("files", "changed", "reason"),
    [
        (
            {"tests/test_shop.py": CHANGED},
            (),
            "tests/test_shop.py: lines of it are changed or removed, and no criterion is named",
        ),
        ({}, (("tests/test_shop.py", 1),), "tests/test_shop.py: is said to be changed"),
        ({"tests/test_shop.py": CHANGED}, (("tests/test_shop.py", 4),), "4: there is no such"),
    ],
)
def test_what_is_said_about_changed_tests_has_to_be_true(
    files: dict[str, str],
    changed: tuple[tuple[str, int], ...],
    reason: str,
    github: FakeGitHub,
    amp: FakeAmp,
    start: Start,
    state_dir: Path,
) -> None:
    said = refused(github, amp, start, specifies({**FEATURE_FILES, **files}, changed=changed))
    assert reason in said
    assert "changedTests" not in record(state_dir)


def deletes(folder: Path, task: str) -> None:
    changes("tests/test_new.py", "")(folder, task)
    (folder / "tests/test_shop.py").unlink()


def renames(folder: Path, task: str) -> None:
    changes("tests/test_new.py", "")(folder, task)
    (folder / "tests/test_shop.py").rename(folder / "tests/test_store.py")


def links(folder: Path, task: str) -> None:
    changes("tests/test_new.py", "")(folder, task)
    (folder / "tests/test_shop.py").unlink()
    (folder / "tests/test_shop.py").symlink_to("test_new.py")


def moves_out(folder: Path, task: str) -> None:
    changes("tests/test_new.py", "")(folder, task)
    (folder / "tests/test_shop.py").rename(folder / "shop_checks.py")


def deletes_and_changes_code(folder: Path, task: str) -> None:
    deletes(folder, task)
    (folder / "price.py").write_text("def price() -> int:\n    return 2\n")


def changes_binary(folder: Path, task: str) -> None:
    changes("tests/test_new.py", "")(folder, task)
    (folder / "tests/test_shop.py").write_bytes(b"\0")


@pytest.mark.parametrize(
    "agent", [deletes, renames, links, moves_out, deletes_and_changes_code, changes_binary]
)
def test_a_file_with_tests_that_is_gone_goes_to_a_person_at_once(
    agent: Agent, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = in_turn(agent)
    said = said_about(github, start, "ready-for-human")
    assert "deletes or renames a file with tests" in said
    assert "tests/test_shop.py\n" in said
    assert len(amp.runs) == 2


@pytest.mark.parametrize(
    ("file", "old", "new", "lost"),
    [
        ("tests/test_shop.py", "def test_open(", "def test_closed(", "test_open"),
        ("tests/test_shop.py", "class Shop(unittest.TestCase)", "class Shop", "Shop"),
        ("tests/test_more.py", "class TestShop:", "class Shop:", "TestShop"),
        ("tests/test_more.py", "async def test_opens", "# def test_opens", "test_opens"),
        ("tests/shop.rs", "fn the_price_is_one", "fn the_price", "the_price_is_one"),
        ("tests/shop.rs", "#[test]\n", "", "the_price_is_one"),
        ("tests/shop.rs", "#[tokio::test(start_paused = true)]\n", "", "the_shop_opens"),
        ("tests/shop.test.ts", 'it("opens"', 'it("is open"', '"opens"'),
        ("tests/shop.test.ts", 'it("opens"', 'it.skip("opens"', '"opens"'),
        ("tests/shop.test.ts", 'it("opens"', 'xit("opens"', '"opens"'),
        (
            "tests/shop.test.ts",
            "it.each([1, 2])",
            "it.skip.each([1, 2])",
            "a test with .each or .for",
        ),
        ("tests/shop.test.ts", '])("sells', '])("sold', '"sells %i"'),
        ("tests/shop.test.ts", '])("buys', '])("bought', '"buys %i"'),
        ("tests/shop.test.ts", "test.concurrent.for([", "test.skip([", "a test with .each or .for"),
        ("tests/first.rs", "#[test] // why\n", "", "it_opens"),
        ("tests/first.rs", "    #[wasm_bindgen_test]\n", "", "it_closes"),
        ("tests/first.rs", "    #[test]\n    #[cfg", "    #[cfg", "a test whose name stands below"),
        (
            "tests/shop.test.ts",
            '.filter(Boolean))("rents',
            '.filter(Boolean))("lends',
            '"rents %i"',
        ),
        ("tests/shop.test.ts", "'closes at", "'shuts at", "'closes at \"eight\"'"),
    ],
)
def test_a_test_that_is_gone_from_its_file_goes_to_a_person_at_once(
    file: str, old: str, new: str, lost: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    before = MORE.get(file, SHOP_TESTS)
    assert old in before
    amp.agent = in_turn(changes(file, before.replace(old, new, 1)))
    said = said_about(github, start, "ready-for-human")
    assert "takes a test away from a file" in said
    assert f"{file}: {lost}" in said
    assert len(amp.runs) == 2


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        (
            "tests/test_more.py",
            "def helper() -> int:\n    return 1",
            "def two() -> int:\n    return 2",
        ),
        ("tests/test_more.py", "(self, n: int)", "(self, n: int, m: int = 1)"),
        ("tests/shop.rs", "fn cents() -> u32 {\n    100", "fn euros() -> u32 {\n    1"),
        ("tests/shop.rs", "async fn the_shop_opens() {\n", "async fn the_shop_opens() {\n\n"),
        ("tests/shop.test.ts", "it.each([1, 2])", "it.each([1, 2, 3])"),
        ("tests/shop.test.ts", '  it.each([1, 2])("sells %i",', TABLE),
        ("tests/shop.test.ts", '["eggs", 3]', '["eggs", 4]'),
        ("tests/first.rs", "mod more {", "mod others {"),
        ("tests/shop.test.ts", '"opens", async', '"opens", { timeout: 9 }, async'),
    ],
)
def test_a_test_that_keeps_its_name_is_not_lost(
    file: str, old: str, new: str, github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    text = MORE[file]
    assert old in text
    new_text = text.replace(old, new).replace("use shop::price;", "use shop::{open, price};")
    amp.agent = in_turn(changes(file, new_text))
    said = said_about(github, start, "ready-for-human")
    assert "takes a test away" not in said
    assert "The tests for this ticket are written" in said


def test_the_task_says_when_a_test_may_change(
    github: FakeGitHub, amp: FakeAmp, start: Start
) -> None:
    amp.agent = in_turn(specifies())
    said_about(github, start, "ready-for-human")
    (task,) = amp.tasks()
    assert "only where a criterion asks for something else than it says" in task
    assert '"changedTests": {' in task
