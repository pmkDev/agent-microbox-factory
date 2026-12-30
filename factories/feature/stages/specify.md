Write the tests that show whether the acceptance criteria in the issue are met, before there is a feature.

1. Find the code that the feature will belong to, and the tests of that code. Put yours next to similar ones and in their style.
2. Test what a person or a caller sees: the output and the exit code of a command, the answer of an HTTP call, the result of a public function. Leave open how it is done. For Rust that is a file in the crate's `tests/`, not a module in the source. Put helpers into the test's own file: a `conftest.py` must stay as it is.
3. Give each test values that a wrong or a half-built feature would get wrong: more than one case, the edges that the criterion names, and what must not happen.
4. Run them. Each one that is to fail must fail at its assertion because the behaviour is missing, and not because of a typing error, a missing import or a fixture. A command that does not know an option yet is a good reason. Only where a test cannot reach that point, add the smallest shell.
5. Nobody may change the tests when the feature is built, so everything but those that are to fail has to pass now: run `ruff check`, `ruff format --check` and `pyright` for Python, `cargo fmt --check` and `cargo clippy` for Rust.

Do not build the feature, and do not mark a test as an expected failure. Ask instead of guessing when a criterion can be read in two ways that need different tests.
