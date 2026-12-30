# The format of a factory

A factory is a directory in the format of the [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec/blob/131a6e04ef01c287967a0470a55a9cf48b05b907/SPEC.md) 0.2.0, limited to what the factory can carry out ([ADR-0001](adr/0001-format-open-factory-spec-subset.md)). This page says what is supported, what is refused and what `x-amp` adds.

## Checking a directory

```sh
uv run --locked factory check <directory>
```

The command reads the directory and nothing else. It starts nothing, writes nothing and needs no network.

| Exit code | Meaning |
|---|---|
| 0 | Accepted. A summary is on standard output. |
| 1 | Refused. Every reason is on standard error, one per line: file, part, reason. |
| 2 | The command was called wrongly. |

It looks at each file on its own first. How the files fit together is checked only when each of them is right, so a second call can show new reasons.

This repository has a review factory in [`factories/review/`](../factories/review), a bugfix factory in [`factories/bugfix/`](../factories/bugfix) and a feature factory in [`factories/feature/`](../factories/feature). Other complete examples are in [`packages/factory/tests/examples/`](../packages/factory/tests/examples).

## Fingerprint

The summary of an accepted directory has its fingerprint: one number for the state of all its files. Two machines with the same one have the same factory. It is SHA-256 over their contents, paths and executable bits, `README.md` included.

- **It depends on nothing else:** not on the place of the directory, on times, owners or git. Empty directories do not count, as in git.
- **How it is made:** for each file, in the order of the bytes of its path, the SHA-256 of its content in hex, ` x ` when its owner may execute it or else ` - `, its path from the root of the directory, and a zero byte. The fingerprint is the SHA-256 of all that.
- **A copy can change the executable bits,** for example on a Windows drive in WSL, where every file counts as executable. Then its fingerprint is another one.

What the factory does names it: [each result on GitHub](controller.md#which-version-did-it), the [evidence record](evidence-record.md#finding-the-work-of-one-fingerprint) and the [page](page.md#what-it-shows).

## Behaviour digest

A second number stands for what the agents get. [`factory trial`](../trials/README.md#the-result) writes it into its result, so that a trial holds for as long as the behaviour stays the same.

- **In it:** the prompts of workers, stages and enabled automations, each worker's model and agent definition, the stages with their proofs and the ways between them, and every skill with its further files.
- **Not in it:** limits, paths, repositories, whom an automation listens to, and what only a person reads, such as descriptions, the `README.md` and where skills came from. To change those needs no new trial.
- **How it is made:** SHA-256 over these parts as JSON with sorted keys, see [`behaviour.py`](../packages/factory/src/factory/behaviour.py). Another version of the controller can make another one, which only means a new trial.

## Files

```text
factory.yaml                               # required, with a blueprint
README.md                                  # optional, for people; only counts for the fingerprint
skill-sources.yaml                         # optional, where foreign skills came from (skills.md)
workers/<name>/worker.md                   # exactly one worker is the foreman
workers/<name>/skills/<skill>/SKILL.md     # only for this worker; wins over a shared skill of the same name
skills/<skill>/SKILL.md                    # for all workers
(workers/<name>/)skills/<skill>/<file>     # what else the skill needs, at most 10 directories deep
automations/<name>/automation.md           # what starts the blueprint
stages/<name>.md                           # prompts that the blueprint refers to; another place is allowed too, at most 10 directories deep
```

- Any other file is refused, and so is a worker that is neither the foreman nor in a stage. Next to a `SKILL.md` any regular file is accepted, of up to 1 MiB and at most 10 directories deep; see [Skills](#skills).
- Symbolic links in the directory are refused and not followed.
- YAML is read strictly: a key that is there twice, a key that is not text (write `"on"`, not `on`), aliases (`*name`), tags (`!!name`) and numbers that are not finite (`.nan`, `.inf`) are errors. A file may have 1 MiB and nest 50 levels.
- For each worker its prompt, its skills with their further files in packed form, the longest prompt of its stages and the longest prompt of an automation must stay below 56 KiB together. AMP takes 64 KiB as a task, and the controller's own text needs the rest. The issue or pull request comes on top, so stay well below.

## Skills

The text of every skill of a worker stands in its tasks, after the worker's prompt. Before the first one the controller puts a fixed text, because most skills are written for a conversation: nobody answers, so the agent decides itself, and a question that only a person can answer belongs into the file with its answer; other skills cannot be called; and the factory's own instructions come before those of a skill.

**Further files,** such as notes and scripts, are packed into the task, which is a shell command. It unpacks them before the agent starts, with their contents and whether they can be executed, and ends the run when that fails. In the box they are in `/tmp/factory-skills/<skill>/`, and the text of the skill is preceded by the name of that folder. That is outside of the target repository's files, so they are in no patch, no draft and no check.

- A worker's own skill replaces a shared one of the same name with all its files.
- The files are there for every worker. A reviewer and the foreman have no tool that starts a program, so for them a script is a text.
- An issue in work keeps the skills and files that it began with.
- [Skills from elsewhere](skills.md) are taken over by a command, which notes their source in `skill-sources.yaml`. The Open Factory Spec has no such file; other tools can ignore it.

## Supported and refused

| Part | |
|---|---|
| `schemaVersion`, `name`, `description` | supported |
| `repositories` | supported, GitHub only; not `deferred` |
| `codeForges` | `github` only |
| `workerDefaults` | `model` only |
| `blueprint` | supported, and required; one level of stages, each with `worker`, `prompt` and `to`, and optionally `displayName`, `description`, `inputs`, `outputs` |
| Worker | `description`, `workerRole`, `model`, prompt |
| Automation | `displayName`, `enabled`, `triggers`, prompt; `worker` only if it names the foreman |
| Skill | `name` (the name of its directory), `description`, `license`, `metadata`, text, [further files](#skills). Every other field is refused by its name, for example `allowed-tools` and `disable-model-invocation` |
| `extends` and what belongs to it (`params`, `staffing`, `workers`, `gateOverrides`), `imports/`, `routers/`, `model: router:…`, a directory of a worker, automation or skill that begins with `@`, a stage's `worker: <alias>/<name>` | refused: a factory is one directory |
| `runners/`, `runner` | refused: AMP and the target repository's `.amp.toml` decide this |
| `scorers/`, `benchmarks/`, `scorerDefaults` | refused for now, planned later |
| `webhooks/`, `integrations` | refused: the controller asks GitHub and talks to nothing else |
| `secrets`, `cloudProviders`, `mcpServers`, `networkPolicy` | refused: no box gets a credential or a way out |
| `hooks` | refused: AMP has none |
| `harness` | refused: AMP's agent definition decides it, see `x-amp.agent` |
| `requiredRepos`, `deferred` | refused: a run works on the repository of its work item |
| `spawnableBy` | refused: the blueprint decides this |
| `agentDefaults` | refused: deprecated, use `workerDefaults` |
| Stages inside a stage, `gates` | refused: the controller has neither; it asks a person on the issue |
| `stage` and overrides such as `model` in an automation | refused: work starts at the blueprint's start, so that no stage goes without its proof |
| Any extension key but `x-amp` | refused |

The rules of the Open Factory Spec for these parts hold too, for example that the blueprint's `worker` is the foreman, that a stage leads to a stage or to `end`, and that `end` can be reached. Beyond it, every stage must be reachable from the start, because nothing else enters one, every way to a stage with the proof `fixed` must pass one with `reproduced`, and every way to one with `reviewed` one with `fixed`. Every worker needs a `model`, its own or that of `workerDefaults`: the controller compares it with the model that answered.

### Triggers

The Open Factory Spec leaves events and filters to the runtime. This one knows, with `provider: github`:

| Event | |
|---|---|
| `issue_labeled` | needs `filter.labels` |
| `pull_request_labeled` | needs `filter.labels` |
| `pull_request_opened` | only for a draft that the factory's own App opened ([which ones](controller.md#release)); without `filter.labels` |

| Filter | Meaning |
|---|---|
| `labels: {all: [<label>, …]}` | Every one of these labels is set. |
| `repos: [<owner>/<name>, …]` | Only these repositories of `factory.yaml`. Without it, all of them. |

A trigger says which events a factory looks at. Whether work may start is not in these files: the controller also checks who set a label ([docs/controller.md](controller.md#release)).

## `x-amp`

Its schema is [`x-amp.schema.json`](../packages/factory/src/factory/schemas/x-amp.schema.json).

### In `factory.yaml`

```yaml
x-amp:
  limits:
    workItemsAtOnce: 3
    workItemsPerDay: 10
    runsPerWorkItem: 10
    dollarsPerWorkItem: 5
    correctionRounds: 2
    reworkRounds: 2
  testPaths: ["tests/**", "packages/*/tests/**"]
  protectedPaths: ["deploy/**"]
```

| Key | Default | Meaning |
|---|---|---|
| `limits.workItemsAtOnce` | 3 | Work items that have a run at the same time. |
| `limits.workItemsPerDay` | 10 | Work items started per UTC day. |
| `limits.runsPerWorkItem` | 10 | Runs for one work item, retries and [the foreman's](controller.md#the-foreman) included, the baseline not. |
| `limits.dollarsPerWorkItem` | no limit | What its runs may [cost](controller.md#cost), in US dollars, before no other one starts. More than 0. |
| `limits.correctionRounds` | 2 | How often a [review of the tests](controller.md#reviewing-the-tests-of-a-feature) may send them back. 0 hands its first findings to a person. Only with a stage that has the proof `agreed`. |
| `limits.reworkRounds` | 2 | How often a [review](controller.md#rework-after-a-review) may send the fix or the feature back. 0 hands its first findings to a person, as every factory does with [findings in tests alone](controller.md#rework-after-a-review). Only with a stage that has the proof `reviewed`. |
| `testPaths` | none; required when a stage has the proof `reproduced`, `fixed`, `specified` or `built` | Where the target repositories keep their tests. A finding in one of these files [starts no rework](controller.md#rework-after-a-review). |
| `protectedPaths` | none | Files no patch may touch, in addition to those that are always protected: `.github/`, `.amp.toml`, `.microbox.toml`, `.gitmodules`, lockfiles and dependency manifests. |

**Lockfiles and dependency manifests** are these, in every directory: those of npm, Yarn, pnpm, Bun and Deno, of uv, Poetry, PDM, Pipenv and setuptools, `*requirements*.txt` and `*requirements*.in`, every `.txt` and `.in` below `requirements/`, `constraints*.txt`, `pylock.toml`, pixi, and those of Cargo with `.cargo/config.toml`, Nix flakes, Go, Bundler, Composer, Maven, Gradle, NuGet, Mix, Pub and Swift. The file names are in [`proof.py`](../packages/factory/src/factory/proof.py). For another package manager, name its files in `protectedPaths`.

The operator's limits hold over these ([docs/controller.md](controller.md#limits)). Paths are glob patterns from the root of the target repository: `*` stands for anything within one name, and `**`, which only stands alone between slashes, for any number of directories; `tests/**` is everything in `tests`. Other special characters, such as `!` or `?`, are refused, and so is a pattern for every file, such as `**` or `**/*`.

### At a stage

```yaml
x-amp:
  proof: reproduced
```

Required at every stage. What the controller has to find proven before the stage counts as done ([ADR-0003](adr/0003-proof-of-a-bug-fix.md)):

| Proof | Meaning |
|---|---|
| `reproduced` | Only test paths were touched, and a check fails because of the new test. |
| `fixed` | No test path and no protected path was touched, and every check passes. |
| `specified` | The tests for the acceptance criteria of a ticket are there and fail where they have to. Outside the test paths only lines were added ([ADR-0007](adr/0007-proof-of-a-feature.md)). |
| `agreed` | Another worker compared those tests with the ticket and found nothing that must be fixed. |
| `built` | No test path and no protected path was touched, and every check passes with the feature, also those that failed with its tests alone. Needs a stage with `agreed` on every way to it. |
| `reviewed` | A review by the factory's own App of the draft's newest commit found nothing that must be fixed. |
| `none` | Nothing is proven here, for example at a review of somebody's pull request. |

**No agent works on a stage with the proof `reviewed`.** The controller [waits there](controller.md#rework-after-a-review) and goes by the findings. So its `worker` is the foreman, its `prompt` and `when` are for people who read the file and reach nobody, and its `to` names `end` and one stage with the proof `fixed`, or `built` for a feature, which leads back to a review:

```yaml
review:
  worker: foreman
  prompt: The controller waits here for the review of the draft.
  to:
    - stage: rework
      when: The review found something outside of tests that must be fixed.
    - stage: end
      when: The review found nothing that must be fixed.
  x-amp:
    proof: reviewed
```

**A stage with the proof `agreed`** comes after one with `specified` on every way. Its `worker` is not the one that wrote the tests. Its `to` names one stage with `specified`, which leads back to a test review, and `end` or one with the proof `built`. The findings decide which of the two is next, so the `when` are for people who read the file:

```yaml
agree:
  worker: reviewer
  prompt: Compare the tests with the ticket.
  to:
    - stage: specify
      when: The review found something that must be fixed.
    - stage: end
      when: The review found nothing that must be fixed.
  x-amp:
    proof: agreed
```

### In a `worker.md`

```yaml
x-amp:
  agent: claude-judging
```

Required. The name of the AMP [agent definition](https://github.com/pmkDev/agent-microbox-platform/blob/main/GLOSSARY.md) the worker runs as. Whether AMP has one of this name shows only when a run starts. The definition fixes the model that works, so the worker's `model` has to name the same one: when another model answers, the controller [does not use the result](controller.md).

A run of AMP is a shell command. For `scripted`, AMP's definition without a model, that is the text of the prompts, so the worker's prompt begins with the script and ends it with `exit 0`. For every other definition the controller starts Claude Code with the text as its prompt.

## What the controller carries out so far

`factory run` ([docs/controller.md](controller.md)) refuses a directory with more than this, and names the part:

- for a review of pull requests, one stage with the proof `none` and `to: end`, and one worker, the foreman, who works on it;
- for a [test that reproduces a bug](controller.md#reproducing-a-bug), one or more stages with the proof `reproduced`, and for [its fix](controller.md#fixing-a-bug) one or more with `fixed` after them, each with `to: end` or, for [its review](controller.md#rework-after-a-review), `to` a stage with `reviewed`. Exactly one of them can be the first. Where a stage has several ways on, [the foreman chooses](controller.md#the-foreman), so another worker has to work on that stage. A single way has no condition: `to: <stage>`, not a list. No stage can be called `baseline`, the name of the controller's own first run;
- for the [tests of a feature](controller.md#writing-the-tests-for-a-feature), one or more stages with the proof `specified`, each with `to: end` or, for [their review](controller.md#reviewing-the-tests-of-a-feature), `to` a stage with `agreed`. For [the feature](controller.md#building-a-feature) one or more with `built` after that, each with `to: end` or `to` a stage with `reviewed`, as for a fix. A factory works on bugs or on features, so this proof and `reproduced` do not go together;
- no `inputs` and `outputs` of a stage;
- triggers with the events `pull_request_labeled` and `pull_request_opened` for the proof `none`, and `issue_labeled` for `reproduced`, `fixed`, `specified`, `agreed` and `built`. The labels of the latter must hold `ready-for-factory`, which the controller replaces by those that say how it stands with the issue;
- `x-amp` at the top of `factory.yaml` with paths only for a factory that works on issues, and `limits.reworkRounds` only with a stage that has the proof `reviewed`, `limits.correctionRounds` only with one that has `agreed`.
