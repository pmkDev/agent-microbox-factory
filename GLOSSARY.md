# Glossary

Terms from AMP (run, run interface, run log, factory state, check, agent definition, repository config, start commit, upstream, mock model, scripted agent) keep the meaning they have in [AMP's GLOSSARY.md](https://github.com/pmkDev/agent-microbox-platform/blob/main/GLOSSARY.md), and terms from agent-microbox (box, placeholder, denial) the one in [agent-microbox's](https://github.com/pmkDev/agent-microbox/blob/main/GLOSSARY.md).

| Term | Meaning | Avoid |
|---|---|---|
| **Factory** | A directory in the Open Factory Spec format that turns one kind of work item into one kind of result ([docs/factory-format.md](docs/factory-format.md)). | pipeline, workflow |
| **Fingerprint** | SHA-256 over all files of a factory directory: their paths, their contents and whether they can be executed ([docs/factory-format.md](docs/factory-format.md#fingerprint)). The same fingerprint always means the same factory. | version, hash |
| **Behaviour digest** | SHA-256 over what the agents get from a factory: prompts, skills, models and agent definitions, without limits, paths and repositories ([docs/factory-format.md](docs/factory-format.md#behaviour-digest)). | |
| **Version file** | A file next to a factory directory that says what an approved version of the factory consists of ([docs/versions.md](docs/versions.md)). Merging it is the approval. | lock file, release (a label) |
| **Safe mode** | The controller starts only factories that match their version files ([docs/versions.md](docs/versions.md#safe-mode-and-free-mode)). Not the safe mode of Claude Code, in which every worker runs in both modes. | strict mode |
| **Free mode** | The controller checks no version file and says so wherever a person reads a result. | unsafe mode |
| **Foreign skill** | A skill that was taken from a source outside of the repository ([docs/skills.md](docs/skills.md)). The others are its own. | plugin (what a source calls a set of skills, hooks and more) |
| **Source** | A git repository or a marketplace that foreign skills come from. A version takes them only from [allowed ones](docs/versions.md#allowed-sources). | registry |
| **Work item** | What a factory works on: an issue for a factory that fixes bugs or builds features, a pull request at one commit for the review factory. | job, task (the text a run gets) |
| **Controller** | The program that carries out what the factories describe. The only part with rights. | orchestrator |
| **Foreman** | The agent that chooses the next step. Its proposal is input to the controller, never a command. | orchestrator, manager |
| **Worker** | An agent with one role, such as implementer or reviewer. The foreman is one too. | bot |
| **Blueprint** | The stages of a factory and the ways between them, in `factory.yaml`. | workflow |
| **Stage** | One part of a blueprint, done by one worker. At one with the proof `reviewed` no agent works: the controller waits for a review. | phase |
| **Step** | What the foreman can propose: a stage, the end, a question to a person, or giving up. The controller says which of them are allowed now ([docs/controller.md](docs/controller.md#the-foreman)). | action |
| **Automation** | The file that says which event on GitHub starts the blueprint. | |
| **Proof** | Facts about runs, or about the review of a draft, that the controller checks itself before a stage counts as done. | |
| **Findings** | What a reviewer says about a pull request or a specification, each with file, line, problem, consequence and whether it must be fixed. They leave the box in one file, `.factory/findings.json` ([docs/controller.md](docs/controller.md)). | comments, issues |
| **Release** | The label by which a person with the right to do so allows the work, and with it its cost. | trigger |
| **Baseline** | The checks of the target repository on the start commit, before anything is changed. They must pass, or a later failure proves nothing. | |
| **Acceptance criterion** | One item with a checkbox under the heading "Acceptance criteria" in an issue. The release approves it ([docs/controller.md](docs/controller.md#writing-the-tests-for-a-feature)). | requirement |
| **By hand** | The mark `(by hand)` at the end of a criterion that no test can prove in a box. A person checks it. | manual |
| **Specification** | The patch of the run that writes the tests for a feature: tests, and shells where they are needed. | spec (the document under `docs/spec/`) |
| **Test review** | The comparison of a specification with the acceptance criteria by another worker, before anything is built. | review (that of a pull request) |
| **Correction** | A new specification after a test review with must-fix findings. | rework (that of a fix) |
| **Proven, held before** | The state of a criterion once the feature is built: one of its tests failed before, or none did. All checks pass with the feature. | done, tested |
| **Shell** | Code outside the test paths that only makes a test run: a function, type or option without behaviour. | stub, mock |
| **Rework** | A change to the fix or the feature after a review of its draft with must-fix findings. | retry (the same stage again after it failed) |
| **Evidence record** | The file that ties together all that happened to one work item ([docs/evidence-record.md](docs/evidence-record.md)). | audit log |
| **Trial set** | Cases by which a factory is measured, as folders: pull requests with planted bugs for a review factory, repositories with one bug for a bugfix factory ([trials/README.md](trials/README.md)). | benchmark (the Open Factory Spec's own format, refused so far) |
| **Trial** | One pass of a factory over a trial set. It passes when all cases do ([trials/README.md](trials/README.md#when-it-passes)). | test run, eval |
| **Held-out test** | The test of a bugfix case that no worker sees. It decides whether the bug is gone ([trials/bugfix/README.md](trials/bugfix/README.md#when-a-case-passes)). | hidden test |
| **Target repository** | A repository that a factory works on, named in its `factory.yaml`. | |
| **Test path** | A place in a target repository where its tests are. A reproduction touches nothing else, a fix never touches it, a specification only adds lines elsewhere. | |
| **Protected path** | A file that no patch of an agent may touch. A person has to take over. | |
| **Operator** | Who runs the factory, with their own access to GitHub and AMP. The operator's limits hold over a factory's. | admin |
| **Page** | The read-only web page that shows factories, runs and the state of AMP ([docs/page.md](docs/page.md)). | dashboard (Grafana's) |
| **Interface** | What the page may ask the controller for. It only reads. Not AMP's run interface. | API |
| **Door** | The container through which a browser reaches the page, which has no network. | proxy (AMP's key proxy) |
