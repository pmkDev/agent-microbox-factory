# Feature factory

Turns a released ticket of agent-microbox-platform into a pull request that says for each acceptance criterion whether it is proven.

- **Starts by the labels `enhancement` and `ready-for-factory`,** both set by somebody with write access. **Setting them starts work that costs money.** Setting them also approves the criteria: they decide what is built.
- **Needs acceptance criteria** in the ticket's text, each with a checkbox under the heading "Acceptance criteria". One that no test can prove in a box, for example because it needs a browser, ends with `(by hand)`. Without one that a test can prove, the ticket only gets a question.
- **Needs a review factory** for the same repository, such as [`factories/review/`](../review), started together with this one. Without its review the work ends after a day, and the draft stays a draft.
- **Needs higher limits than the operator's defaults:** `--max-runs-per-work-item 30`. This factory allows 30 runs and $10 for each ticket, and the lower limit holds. At best a ticket needs 3 runs, at worst 9, without a retry and the foreman. The bugfix factory names no number of its own, so in one controller with this one it keeps its 10.

```mermaid
flowchart LR
  A[specify: tests that fail] --> T[another agent reviews the tests]
  T -->|must be fixed, at most twice| A
  T -->|nothing must be fixed| B[build: every check passes]
  B --> C[draft pull request] --> D[review]
  D -->|must be fixed, at most twice| E[rework] --> D
  D -->|only tests must be fixed| G[a person takes over]
  D -->|nothing must be fixed| F[ready for a person to merge]
```

`factory.yaml` holds the paths where the platform keeps its tests, and files that no agent may touch because they decide how the checks run. What each step proves is in [docs/controller.md](../../docs/controller.md#writing-the-tests-for-a-feature).

Its implementer gets `tdd` and `codebase-design` from [Matt Pocock's skills](https://github.com/mattpocock/skills) 1.3.2 (MIT), unchanged ([skill-sources.yaml](skill-sources.yaml)). The trials that decide which of them stay are still to come ([#100](https://github.com/pmkDev/agent-microbox-factory/issues/100)).
