Write one test that fails because of the bug in the issue.

1. Follow the steps in the issue through the code until you know the line that is wrong.
2. Add the test where the tests of that code are, next to similar ones and in their style. Test what a caller sees, not how the code does it. For Rust that is a file in the crate's `tests/`, not a module in the source. Put helpers into the test's own file: a `conftest.py` must stay as it is.
3. Run it. It must fail at its assertion, or with the very error that the issue reports, and not because of a typing error, a missing import or a fixture.
4. Check it against the issue: would it pass once the bug is fixed as the issue expects, and does it leave open how?

Do not mark it as an expected failure, and do not fix the bug. Run `ruff check` and `ruff format --check` on a Python test, or `cargo fmt --check` for Rust: apart from your test, every check should still pass.
