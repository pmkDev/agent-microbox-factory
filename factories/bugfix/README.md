# Bugfix factory

Turns a released bug report of agent-microbox-platform into a pull request with a proof.

- **Starts by the labels `bug` and `ready-for-factory`,** both set by somebody with write access. An issue with only one of them is left alone. **Setting them starts work that costs money.**
- **Needs a review factory** for the same repository, such as [`factories/review/`](../review), started together with this one. Without its review the work ends after a day, and the draft stays a draft.

```mermaid
flowchart LR
  A[reproduce: a test that fails] --> B[fix: every check passes]
  B --> C[draft pull request] --> D[review]
  D -->|must be fixed, at most twice| E[rework] --> D
  D -->|only tests must be fixed| G[a person takes over]
  D -->|nothing must be fixed| F[ready for a person to merge]
```

`factory.yaml` holds the paths where the platform keeps its tests, and files that no agent may touch because they decide how the checks run. What each step proves is in [docs/controller.md](../../docs/controller.md). How well it fixes bugs can be measured with the [trial set](../../trials/bugfix/README.md).

Its implementer gets `tdd`, `diagnosing-bugs` and `codebase-design` from [Matt Pocock's skills](https://github.com/mattpocock/skills) 1.3.2 (MIT), unchanged ([skill-sources.yaml](skill-sources.yaml)). The trials that decide which of them stay are still to come ([#100](https://github.com/pmkDev/agent-microbox-factory/issues/100)).
