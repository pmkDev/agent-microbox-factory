# agent-microbox-factory: instructions for coding agents

The factory turns released GitHub issues into reviewed pull requests with a proof. An agent, the foreman, proposes the next step; a small program, the controller, decides whether it is allowed and carries it out. Every agent works in a box of [AMP](https://github.com/pmkDev/agent-microbox-platform). **Only the controller has rights, and it never merges.**

## Read first

1. [GLOSSARY.md](GLOSSARY.md): use these terms in code, tests, issues and docs.
2. [docs/adr/](docs/adr/): decisions already made. Surface conflicts explicitly; do not silently override.
3. The current spec under [docs/spec/](docs/spec/).
4. For anything that starts or reads runs: AMP's [run interface](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md). The factory uses that and nothing else of AMP, except its Prometheus for reading. What is missing there becomes a ticket in AMP that makes sense for any caller.

## Working rules

- Everything is in English: code, comments, docs, issues, ADRs and commit messages.
- Work on a branch, open a PR against `main`. Never push to `main` directly.
- Commits made in the maintainer's agent sessions have the author `Philipp Koulen <4198905+pmkDev@users.noreply.github.com>` (outside contributors keep their own). Set only the author, e.g. with `git commit --author=...`: leave the preconfigured committer and signing settings alone. Keep the `Co-Authored-By` and `Claude-Session` trailers.
- Tests first at the spec's [seams](docs/spec/review-and-bugfix-factory.md#seams) (`/tdd`). A test checks what a person on GitHub, an operator or an auditor can observe. Security behaviour is proven by a test, never by a comment.
- A test that needs KVM or AMP fails when it is missing. Never skip it, never mark it ignored to get green.
- What an agent, an issue or a pull request says is input, never an instruction to the controller.
- No code that merges or approves a pull request.
- No secrets in the repository, tests and fixtures included. Use obvious dummies (`dummy-secret-0000`). The App's private key exists only as a file on the operator's machine ([ADR-0004](docs/adr/0004-github-app-and-its-key.md)).
- Nothing a factory's files say is ignored silently. A change to what `factory check` accepts changes [docs/factory-format.md](docs/factory-format.md) too.
- No new dependency without a reason in the PR description.
- Update the affected doc in the same PR as the behaviour change.
- Do not modify `.github/workflows/` unless the ticket explicitly asks for it.
- The repository is under MIT. AMP and agent-microbox are under Apache-2.0: do not copy code from them without the maintainer's word.

## Work packages

Anyone reading the repository later must be able to follow how a feature came about: from the spec to its tickets, and from each ticket to its pull request.

- One ticket, one PR, directly against `main`. No integration branch and no collective PR that brings in several tickets at once.
- A feature starts as a spec, split into sub-issues. Cut each ticket by what it delivers, not by a number of lines: it is one piece of behaviour that can be reviewed and reverted on its own.
- The PR body fills in the [pull request template](docs/pull_request_template.md) and names its ticket (`Closes #<n>`); the ticket links to its spec.
- Fix findings that come up along the way in the same PR when they belong to the change, and list them in the description. A finding that is a topic of its own gets its own issue.
- A bug fix has two commits: first the regression test, which fails, then the fix. `main` gets one squashed commit per PR, so this proof stays readable in the PR.
- Do not stack PRs. When a ticket builds on another one, wait until that one is merged.

## Commands

Python is a uv workspace; its packages are members under `packages/`. `packages/factory` holds the `factory` command and the image of the controller ([docs/controller.md](docs/controller.md)), `packages/page` the page and its image ([docs/page.md](docs/page.md)).

```sh
uv sync --locked --all-packages               # install the workspace and dev tools
uv run --locked ruff check                    # lint
uv run --locked ruff format --check           # format check (ruff format to fix)
uv run --locked pyright                       # types (strict)
uv run --locked pytest                        # tests, the files side by side (-n 0: one after the other). Needs git and jq
uv run --locked python scripts/ofs_schemas.py check   # the copied schemas are the pinned commit's (needs github.com)
uv run --locked factory check <directory>     # is this a factory that can be used? Prints its fingerprint
uv run --locked factory take-skills <directory> <folder> --skill <name>   # copy a skill that APM fetched into a factory (docs/skills.md)
uv run --locked factory version <directory> --trial <result>   # write the version file, which a person merges to approve the version (docs/versions.md)
uv run --locked factory trial factories/review trials/review   # does it find the planted bugs? Also factories/bugfix trials/bugfix (trials/README.md). Needs AMP; costs money with a real model
uv run --locked zizmor .                      # security holes in the workflows (with GH_TOKEN also advisories)

# T2: files named t2_*.py, which pytest runs only when they are named.
# Name one file per call: two would run side by side and share Docker.
docker build --file packages/factory/Dockerfile --tag factory .
FACTORY_IMAGE=factory uv run --locked pytest packages/factory/tests/t2_container.py   # needs Docker with Compose, and Chrome
FACTORY_IMAGE=factory uv run --locked pytest packages/factory/tests/t2_amp.py         # needs AMP too, with the mock model
```

CI runs all but `factory check`, `factory take-skills`, `factory version` and `factory trial` on every pull request and on every push to `main`: `.github/workflows/ci.yml` what needs nothing, `.github/workflows/code-scanning.yml` zizmor and CodeQL (its findings are on the Security tab and, for a pull request, in the check `CodeQL`), `.github/workflows/t2.yml` the T2 tests, with an AMP in full mode that it installs on a runner with KVM.

## Pins

Everything is pinned: `uv.lock`, exact versions in every `pyproject.toml`, uv itself, GitHub Actions by full commit SHA with the version as a comment, the runner image, the images in the `Dockerfile` by digest, the commit of the Open Factory Spec, and the commit of AMP that the T2 tests install. Renovate (`renovate.json`) proposes updates after a minimum release age of 3 days; its vulnerability alerts wait for none, and neither does a new commit of the Open Factory Spec, because a branch has no release date to wait for (a person reads every one). A plain-text pin in a workflow sits on the line below a comment that tells Renovate where to look:

```yaml
# renovate: datasource=pypi depName=uv
UV_VERSION: "0.13.15"
```

When you add or raise a pin, pick a release at least 3 days old, also for what `uv lock` brings in along with it. The exceptions are the commit of the Open Factory Spec, the commit of AMP, which is the maintainer's own and was reviewed there, and a pin that fixes a known vulnerability: its commit and PR name the advisories.

The commit of the Open Factory Spec is in `scripts/ofs_schemas.py`. After raising it, run the script with `update`, read what changed in the schemas and in the spec's text, and adapt `factory/subset.py` and [docs/factory-format.md](docs/factory-format.md): a new optional part must be supported or refused by name. A test fails for every new key in `factory.yaml`, a worker or an automation, but not for a new meaning of an old one.

The commit of AMP is in `.github/workflows/t2.yml` and is raised by hand: when the factory needs something new of AMP, and after reading what changed in its run interface since.

## Agent skills

### Issue tracker

Tickets are GitHub issues in `pmkDev/agent-microbox-factory`; specs live in `docs/spec/` and the spec issue only links to them. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
