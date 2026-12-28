# Contributing

Contributions are welcome, from a typo to a feature. The factory is maintained by one person, so small pull requests with a clear reason get in fastest.

**Found a security hole?** Do not open an issue or a pull request for it. Report it privately: on the **Security** tab, choose [**Report a vulnerability**](https://github.com/pmkDev/agent-microbox-factory/security/advisories/new).

## Before you start

1. **Open an issue first,** or comment on an open one, and wait for an answer before you put work into it. A typo or a broken link needs no issue.
2. **One topic per pull request.** Everything in the diff serves what the title says. Other things you find on the way get their own issue.
3. **Read [AGENTS.md](AGENTS.md).** It has the rules, commands and conventions for people and coding agents alike; [GLOSSARY.md](GLOSSARY.md) has the terms.

## The pull request

- **Show that it works.** A bug fix starts with a commit whose test fails, and the next commit fixes it. New behaviour comes with a test.
- **Fill in the [template](docs/pull_request_template.md):** what changes, the evidence, and what could go wrong. Name the issue (`Closes #<n>`).
- **Run the checks** before you push:

  ```sh
  uv sync --locked --all-packages
  uv run --locked ruff check && uv run --locked ruff format --check && uv run --locked pyright
  uv run --locked pytest
  ```

  You need neither AMP nor a model for these. CI runs the tests that do.

- **Sign your commits,** so that GitHub shows them as [Verified](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits). `main` takes signed commits only, and GitHub can refuse to merge a pull request that has unsigned ones.
- **Coding agents are fine.** You answer for every line all the same: say that you used one, and be able to explain the change yourself.
- **No real secrets,** also not in tests. Use obvious dummies (`dummy-secret-0000`).

## Parts that need more care

A change to one of these needs an issue in which the maintainer has agreed to it, and is not mixed with unrelated changes:

| Part | Why |
|---|---|
| `.github/`, the `Dockerfile`s, `scripts/` | They run with rights, in CI or on an operator's machine. |
| Dependencies, lockfiles, other [pins](AGENTS.md#pins) and `renovate.json` | They decide which foreign code comes in, and the diff does not show it. |
| The controller | It alone has rights on GitHub, and it never merges. |
| `factories/`, `AGENTS.md`, `CLAUDE.md` | Agents follow them. |

## What happens then

1. **CI waits for the maintainer.** Workflows of a pull request from outside start only once the maintainer has looked at the diff and approved the run. After each push that can take a while.
2. **Code scanning** looks for security holes in the code (CodeQL) and in the workflows ([zizmor](https://docs.zizmor.sh/)). It finds known patterns, not every hole, and replaces no review.
3. **The review** reads the parts above first, then asks: does the diff do only what the title says, does a test prove it, and is every line understood? What is unclear is asked, not merged.
4. **Only the maintainer merges.** A pull request that does not fit is closed with a reason.

Your contribution is licensed like the repository: [MIT](LICENSE).
