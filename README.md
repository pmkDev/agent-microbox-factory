# agent-microbox-factory

Turns released GitHub issues into reviewed pull requests with a proof. You set a label on a bug report. One agent writes a test that fails because of the bug, another run fixes the bug without touching that test, and a reviewer reads the result with fresh eyes. A ticket for a feature goes the same way: its acceptance criteria become tests first. You get a pull request to read and merge, or a comment that says why the work stopped and what there is so far.

Every agent works in a microVM of [agent-microbox](https://github.com/pmkDev/agent-microbox), started by [AMP](https://github.com/pmkDev/agent-microbox-platform). A small program, the controller, is the only part with rights on GitHub. **It never merges.**

```mermaid
flowchart LR
  I[Issue with the labels<br>bug and ready-for-factory] --> R[A test that fails]
  R --> F[The fix: every check passes]
  F --> D[Draft pull request]
  D --> V[Review]
  V -->|must be fixed,<br>at most twice| W[Rework] --> V
  V -->|nothing must be fixed| P[Ready for a person to merge]
  R -.->|no proof| H[A question or a report<br>on the issue]
  F -.->|no proof| H
  V -.->|only tests must be fixed,<br>or no rounds left| H
```

## Status

December 2026: in development, tried out by its maintainer on AMP's own repository.

- **Works today:** a [review factory](factories/review), a [bugfix factory](factories/bugfix) and a [feature factory](factories/feature), [limits](docs/controller.md#limits) for runs and cost, an [evidence record](docs/evidence-record.md) of each work item, and a [page](docs/page.md) that shows it all.
- **Tried with real Claude** (Opus 5.5 and Sonnet 5.5; the factories have since moved to 5.6): the review factory found all nine bugs planted in its [trial set](trials/review/README.md). Together the review and the bugfix factory fixed and reviewed [one real bug](https://github.com/pmkDev/agent-microbox-platform/issues/187) in 61 minutes and for $0.66, by AMP's estimate, and the fix is merged ([pull request](https://github.com/pmkDev/agent-microbox-platform/pull/231)). With Opus 5.6 and Sonnet 5.6, the feature factory then built [one small feature](https://github.com/pmkDev/agent-microbox-platform/issues/234) that the review factory passed: $4.07 for the attempt that succeeded, $6.83 with the two that did not, and the feature is merged ([pull request](https://github.com/pmkDev/agent-microbox-platform/pull/242)). [The acceptance run](docs/acceptance.md) says what did not work and how to repeat it.
- **Not shown yet:** the bugfix factory on its [trial set](trials/bugfix/README.md), a rework on the real GitHub, a pull request from a fork, a hard bug, and the bugfix factory with the 5.6 models. One run is a sample, no rate.

![The page after the acceptance run: work items of both factories, with their runs, times and costs](docs/images/acceptance-page.png)

## Set it up

You need a machine on which AMP runs in [full mode](https://github.com/pmkDev/agent-microbox-platform#set-it-up), Docker with Compose, [uv](https://docs.astral.sh/uv/), the [GitHub CLI](https://cli.github.com/), signed in, and a GitHub account that owns the target repository. With real Claude every run costs money.

Get this repository; the commands of the steps run in its root:

```sh
git clone https://github.com/pmkDev/agent-microbox-factory.git
cd agent-microbox-factory
```

1. **AMP:** install it, switch it to [real Claude](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/real-claude.md), and make it [reachable](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#reaching-it) on this machine. While the mock model answers, the factory waits.
2. **The target repository:** the bugfix and the feature factory need an [`.amp.toml`](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/repository-config.md) there with the checks that a fix or a feature has to pass.
3. **The GitHub App:** [create it, apply the rules and install it](docs/github-app.md). The factory works as this private App of yours. The rules keep it from merging and from everyone else's branches. Adapt the rule files first ([what to change](docs/github-app.md#apply-the-rules)): they name the maintainer's account, and Renovate, which you may not use.
4. **The factories:** the three in [`factories/`](factories) name the maintainer's repositories. Copy them, and change `repositories` and, for bugs and features, `testPaths` and `protectedPaths` in `factory.yaml` ([format](docs/factory-format.md)). Read the prompts in `workers/` and `stages/` too: those of the bugfix and the feature factory describe AMP's repository. Then [check them](#check-a-factory-directory).
5. **The controller:** [build it, create the labels and start it](docs/controller.md#running-it) with the factories that you want. Set a limit, for example `--max-dollars-per-work-item 5`; it holds for each work item of every factory. The feature factory needs `--max-runs-per-work-item 30`. It brings a limit of $10 for a ticket itself, and the lower one holds. If you want the page of step 6, do [step 1 of its guide](docs/page.md#starting-it) first: it makes a folder and adds two lines to this command.
6. **The page,** if you want it: [start it](docs/page.md#starting-it) and open <http://127.0.0.1:8090>.

Then set `bug` and `ready-for-factory` on an issue, or `enhancement` and `ready-for-factory` on a ticket that lists its [acceptance criteria](docs/controller.md#writing-the-tests-for-a-feature). The first of these commands ends all work and keeps it stopped, also after a restart. The second lets work start again ([restart and stop](docs/controller.md#restart-and-stop)):

```sh
docker exec factory factory stop
docker exec factory factory resume
```

## Check a factory directory

A factory is a directory of reviewed files in the format of the [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec) 0.2.0. This command says whether the factory can use it, and starts nothing:

```console
$ uv run --locked factory check packages/factory/tests/examples/bugfix
packages/factory/tests/examples/bugfix: accepted
  name: Example bugfix factory
  repositories: acme/shop
  foreman: foreman
  workers: foreman, implementer
  stages: reproduce (proof: reproduced), fix (proof: fixed), review (proof: reviewed), rework (proof: fixed)
  automations: issue-released
```

What a directory may hold is in [docs/factory-format.md](docs/factory-format.md).

## The factories

| | [Review factory](factories/review) | [Bugfix factory](factories/bugfix) | [Feature factory](factories/feature) |
|---|---|---|---|
| **Works on** | pull requests | issues about a bug | tickets with acceptance criteria |
| **Starts** | with the label `ready-for-review`; on the factory's own drafts by itself | with the labels `bug` and `ready-for-factory` | with the labels `enhancement` and `ready-for-factory` |
| **Result** | its findings as a comment, never an approval | a draft pull request with the test and the fix, which becomes ready once a review finds nothing that must be fixed | the same with the tests for the criteria and the feature; it says of each criterion whether it is proven, held before or is left to a person |
| **Model** | Opus 5.6 | Opus 5.6 chooses the next step, Sonnet 5.6 writes test and fix | Opus 5.6 chooses the next step and reviews the tests before the feature is built, Sonnet 5.6 writes tests and feature |

- **A label starts work only when somebody with write access set it.** It allows the cost, too.
- **The bugfix and the feature factory need a review factory** for the same repository, started together with it.
- **The controller judges the proof, not an agent:** a test has to fail before the fix or the feature, which may touch neither a test nor a protected file, and every check has to pass afterwards ([how](docs/controller.md#reproducing-a-bug)).

## Limits

- **A review is a text by an agent, not a check.** What the author of a pull request wrote can talk it into missing something. It only reads: nothing of the pull request runs while it is made ([what an author can do](docs/controller.md#what-an-author-can-do)).
- **A proof shows that a test failed and now passes,** not that it fails for the reported reason. Read the test and the fix before you merge.
- **A feature can pass every test and still do something else besides.** The proof is about the criteria that have a test.
- **A check that fails by chance ends the work** on an issue, because the checks have to pass before anything is changed.
- **The App can rewrite releases on GitHub.** [No rule there covers that](docs/github-app.md#the-rule-for-tags).

## Documentation

[Acceptance run](docs/acceptance.md) · [Trial of APM](docs/apm-trial.md) · [Controller](docs/controller.md) · [Factory format](docs/factory-format.md) · [GitHub App](docs/github-app.md) · [Page](docs/page.md) · [Evidence record](docs/evidence-record.md) · [Trials](trials/README.md) · [Skills from elsewhere](docs/skills.md) · [Versions](docs/versions.md) · [Specs](docs/spec/) · [Decisions](docs/adr/) · [Glossary](GLOSSARY.md)

## Contributing

Contributions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) says how, and which parts need more care. [AGENTS.md](AGENTS.md) has the rules and commands, [GLOSSARY.md](GLOSSARY.md) the terms, [docs/adr/](docs/adr/) the decisions.

## License

[MIT](LICENSE). The schemas in `packages/factory/src/factory/schemas/open-factory-spec/` are Warp's, under the [MIT license](packages/factory/src/factory/schemas/open-factory-spec/LICENSE) next to them.
