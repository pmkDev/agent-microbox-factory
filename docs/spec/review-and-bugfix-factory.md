# Spec: Review factory and bugfix factory

Status: approved (maintainer, 2026-12-27)
Date: 2026-12-27

The design comes from the grilling session of 2026-12-27 with the maintainer. What was decided while writing is under [Decided after the session](#decided-after-the-session).

**Changed since:** issues are released with `ready-for-factory` instead of `ready-for-agent`, which now stands for a Claude session ([spec of the feature factory](feature-factory.md#github)).

Terms are those of [AMP's glossary](https://github.com/pmkDev/agent-microbox-platform/blob/main/GLOSSARY.md); new ones are in [GLOSSARY.md](../../GLOSSARY.md) and under [Terms](#terms).

## Problem Statement

[AMP](https://github.com/pmkDev/agent-microbox-platform) executes one run of a coding agent safely, checks its patch and records it. Everything around that run is still my work:

- I pick the ticket, write the task, start the run, read the result and open the pull request.
- A green check says that nothing broke. It does not say that the reported bug existed and is gone.
- Nobody but me reviews an agent's patch, and an agent that judges its own work is no reviewer.
- How many attempts a ticket took, how long it lasted and why it failed is written down nowhere.

## Solution

I put a label on a GitHub issue and get a reviewed pull request with a proof, or a clear reason why there is none.

A **factory** is a directory of reviewed files that says what starts it, which agents work in it, in which stages, and what has to be proven. The first two:

1. **Review factory**, built first: reads a pull request with fresh eyes and posts its findings.
2. **Bugfix factory**, built directly after it: one run writes a test that fails because of the bug, another run fixes the bug without touching that test, and the review factory reviews the result.

```mermaid
flowchart LR
  I[Issue: bug + ready-for-agent] --> R[Reproduce: test only]
  R -->|test fails on the start commit| F[Fix: test locked]
  F -->|all checks pass| D[Draft pull request]
  D --> V[Review factory]
  V -->|must-fix findings, at most twice| F
  V -->|nothing must-fix| P[Pull request ready]
  P --> M[Merge, decided on GitHub]
  R -->|not reproducible| N[needs-info]
  F -->|attempts used up| H[ready-for-human]
```

An agent, the **foreman**, decides what happens next. A small program, the **controller**, carries it out. Only the controller starts runs, talks to GitHub, keeps the limits and judges the proof. The factory never merges.

The code is public. Whoever runs it does so privately, with an access of their own.

## User Stories

### Defining a factory

1. As a maintainer, I want each factory to be one directory of files, so that I can review, version and copy it like code.
2. As a maintainer, I want these files to follow the Open Factory Spec 0.2.0, so that I use an existing format instead of inventing one.
3. As a maintainer, I want a file that uses a part the factory does not support to be refused with the name of that part, so that nothing is ignored silently.
4. As a maintainer, I want to check a directory without starting anything, so that a mistake shows in CI.
5. As a maintainer, I want to name the proof a stage requires, so that "done" is not the agent's opinion.

### Starting work

6. As a maintainer, I want to release an issue with the labels `bug` and `ready-for-agent`, so that I decide what costs money.
7. As a security reviewer, I want the factory to act only on a label set by someone with the right to do so, so that strangers cannot start runs in a public repository.
8. As a security reviewer, I want an issue that was edited after its release to need a new release, so that nobody swaps the task after my approval.
9. As a security reviewer, I want comments of people without write access to stay out of the task, so that they are no way in for hidden instructions.
10. As a maintainer, I want to see on the issue which state the work is in, so that I need no other tool to follow it.

### Reviewing pull requests

11. As a maintainer, I want every draft pull request of the bugfix factory to be reviewed automatically, so that I see only what passed a second pair of eyes.
12. As a maintainer, I want to request a review of any other pull request with a label, so that work from my own sessions gets the same check.
13. As a maintainer, I want Renovate's pull requests to be left out, so that routine updates cost nothing.
14. As a security reviewer, I want a stranger's pull request to be reviewed only after its release, and only at the commit that was released, so that a later push changes nothing.
15. As a maintainer, I want each finding to name file, line, problem, consequence and whether it must be fixed, so that I can act on it.
16. As a maintainer, I want the reviewer to see the issue, the test and the patch but not the author's reasoning, so that it is not talked into agreeing.
17. As a maintainer, I want the review to be advice and never an approval, so that approving stays with people.

### Fixing bugs

18. As a maintainer, I want a test that fails on the start commit before any fix is written, so that the bug is proven.
19. As a maintainer, I want a failure to count only when the repository's checks passed without the new test, so that a check that was already red proves nothing.
20. As a maintainer, I want the fix to come from a separate run that cannot change the test, so that nobody bends the test to the fix.
21. As a maintainer, I want all checks to pass on the fix, so that it breaks nothing else.
22. As a maintainer, I want the pull request to hold the test and the fix as two commits, so that a reader can follow the proof.
23. As a maintainer, I want must-fix findings to go back to the implementer at most twice, so that a hopeless case ends.
24. As a maintainer, I want a bug that cannot be reproduced to end in `needs-info` with a concrete question and what was tried, so that I or the reporter can help.
25. As a maintainer, I want no pull request without a proof, ever, so that every one I open is worth reading.
26. As a maintainer, I want patches that touch protected files or add dependencies to stop and go to a person, so that such decisions stay mine.

### Orchestration

27. As a maintainer, I want an agent to interpret results and phrase the next task, so that the factory can react to what a fixed script did not foresee.
28. As a security reviewer, I want that agent to work in a box and only propose the next step, so that a hidden instruction in an issue cannot start runs or write to GitHub.
29. As a security reviewer, I want the controller to accept only steps the blueprint allows and whose proof holds, so that the agent cannot declare a red test unimportant.
30. As an operator, I want work to continue after a restart where it stood, so that a reboot costs no ticket.

### Limits and operation

31. As an operator, I want to set how many tickets run at once, how many start per day and how many runs a ticket may take, so that the factory fits my machine and budget.
32. As an operator, I want my limits to hold over whatever a factory's files say, so that a pull request cannot raise them.
33. As an operator, I want the factory to say so and wait when the model upstream is the mock model, so that no ticket is worked on with scripted answers by mistake.
34. As an operator, I want one container that I start next to AMP, so that the same image can later move to a server.
35. As an operator, I want to stop everything at once, so that a mistake stays small.

### Seeing what happens

36. As an operator, I want one page that shows factories, runs and the state of AMP, so that I do not have to open four tools.
37. As an operator, I want to follow a run's log there live, so that I see what an agent does.
38. As an operator, I want duration, attempts, rework, reason of failure and cost per ticket, so that I know whether the factory is worth it.
39. As a security reviewer, I want that page to be able to change nothing and to hold no credential, so that it is no way in.
40. As an operator, I want the factory to go on when that page is down, so that watching never disturbs the work.

### Evidence and companies

41. As an auditor, I want one record per ticket with issue, release, runs, patch, checks, review and merge, so that I can follow a change from start to end.
42. As an auditor, I want to export these records as files, so that I need no access to the system.
43. As a company, I want roles and rules for several approvers to have a place in the design, so that they can be added without a rebuild.
44. As a maintainer, I want GitHub to enforce who may merge, so that the factory does not control itself.

## Implementation Decisions

### Terms

- **Factory:** a directory in the Open Factory Spec format that turns one kind of work item into one kind of result.
- **Work item:** what a factory works on: an issue for the bugfix factory, a pull request at one commit for the review factory.
- **Controller:** the program that carries out what the factories describe. The only part with rights.
- **Foreman:** the agent that chooses the next step. Its proposal is input to the controller, never a command.
- **Worker:** an agent with one role, such as implementer or reviewer.
- **Proof:** facts about runs that the controller checks itself before a stage counts as done.
- **Release:** the label by which a person with the right to do so allows the work, and with it its cost.
- **Evidence record:** the file that ties together all that happened to one work item.

### Boundary to AMP

- The controller uses AMP's [run interface](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md) version 1 to start, follow, stop and read runs ([ADR-0015](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/adr/0015-versioned-run-interface.md)). AMP knows nothing about the factory.
- **One exception, for reading only:** platform numbers and alerts come from AMP's Prometheus. AMP promises no stable metric names today, so the page treats each number as optional.
- Every agent, the foreman included, works in a box. No box ever gets a GitHub credential or a way to AMP's interface.
- Only a patch leaves a box. So the foreman's proposal and the reviewer's findings are one JSON file in the patch of their run. The controller checks it against a schema and discards the rest.
- AMP forgets its runs when it restarts and deletes large outputs after 90 days. The factory therefore keeps what its evidence needs. A run that AMP no longer knows counts as failed.

### Format

- A subset of [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec/blob/main/SPEC.md) 0.2.0, validated against its published JSON schemas at a pinned commit.

| Part | First version |
|---|---|
| `factory.yaml` with `blueprint` | yes |
| `workers/`, exactly one foreman | yes |
| `skills/` | yes; the controller puts them into the task text, whose limit in AMP is 64 KiB |
| `automations/` | yes, GitHub triggers only |
| `runners/` | refused: AMP and the target repository's `.amp.toml` decide this |
| `scorers/`, `benchmarks/` | refused for now, planned later |
| `webhooks/`, `imports/`, `extends`, `mcpServers`, `hooks`, `secrets` | refused |

- What the format lacks goes under one extension key, `x-amp`: the proof of a stage, limits, protected paths, test paths, and the AMP agent definition of a worker.
- The format asks for a foreman that drives the blueprint and judges its conditions. That stays true here, within what the controller allows.

```text
factories/
├── review/
│   ├── factory.yaml
│   ├── workers/reviewer/worker.md        # foreman and reviewer in one: there is only one step
│   ├── skills/…
│   └── automations/…/automation.md
└── bugfix/
    ├── factory.yaml                      # blueprint: reproduce, fix, review, rework
    ├── workers/{foreman,implementer}/worker.md
    ├── skills/…
    └── automations/issue-released/automation.md
```

### Foreman and controller

- The foreman gets the issue, the results so far and the list of steps that are allowed now. It answers with one step, the task for it and a reason, or with a question for a person, or with giving up.
- The controller offers only steps that the blueprint names and whose required proof holds. A proposal outside that list is refused once with the reason; a second one ends in `ready-for-human`.
- The foreman is asked only where there is a choice. A stage with one way on needs no decision and no run.
- The reasons go into the evidence record.

### Proof of a bug fix

1. **Baseline:** the checks of the target repository's `.amp.toml` pass on the start commit. AMP's `scripted` agent triggers them, which costs no model call, and the result is kept per commit. If they do not pass, the ticket ends in `ready-for-human`.
2. **Reproduce:** the patch touches test paths only. At least one check is `failed`, none is `error` or `timed_out`, and the output of the failed check names the new test.
3. **Fix:** the start commit is the old one plus the test. The patch touches no test path and no protected path, and every check has `passed`.
4. **Rework** after a review meets the same conditions as the fix.

- Whether the test fails for the reported reason and not for another one is a judgement. The reviewer is asked exactly that.
- Protected by default: `.github/`, `.amp.toml`, `.microbox.toml`, lockfiles and dependency manifests. In full mode agent-microbox refuses workflow changes anyway.
- A repository without checks in its `.amp.toml` cannot use the bugfix factory. agent-microbox has none today and gets one in a ticket of its own; until then the bugfix factory works on the platform's repository only.

### GitHub

- **Identity:** a private GitHub App owned by the operator, installed only in the repositories it works on. It may write issues, pull requests and contents, and has no right to workflows or administration. The controller exchanges its private key for tokens that live an hour at most.
- **The key** is a file mounted into the controller's container, never an environment variable, an argument, a log line or part of an image. AMP's rule against real credentials on the developer machine ([ADR-0006](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/adr/0006-no-real-credential-on-developer-machine.md)) gets a deliberate exception for it, in an ADR of this repository.
- **No inbound connection:** the controller asks GitHub every minute. That works behind any router and needs no public address.
- **Labels are the state.** `bug` stays, one of the others is set:

| State | Label |
|---|---|
| released | `ready-for-agent` |
| in work | `in-progress` |
| not reproducible, or unclear | `needs-info`, with a question in a comment |
| attempts or limits used up, protected file, broken baseline | `ready-for-human`, with a report in a comment |

- **Release:** the controller looks up who set the label and what right that account has. Without write access it removes nothing, starts nothing and says so once.
- **Merging:** a rule on `main` in each target repository allows it to the maintainer, whose own Claude sessions act under the same account, and to Renovate. Neither the App nor anyone else may merge. The controller has no code that merges or approves.
- Everything an agent wrote is checked for credentials before it is posted.

### Bugfix and review together

- The two factories meet only on GitHub: the bugfix factory opens a draft, the review factory posts a review, the bugfix factory reads it. Each works without the other.
- After at most two rounds of rework the pull request becomes ready, or the issue `ready-for-human` with the open findings. The draft then stays a draft. No rework starts when all findings that must be fixed are in tests, which it may not change.
- A review belongs to one commit. A new commit needs a new one.

### Models

- Foreman and reviewer use Opus, the implementer Sonnet. AMP fixes the model in its agent definitions, so each role needs one there.
- AMP reports which model answered. The controller compares it with the worker's file, and a difference fails the run.

### Limits

| Limit | Default | Set in |
|---|---|---|
| Work items at once | 3 per factory | factory, capped by the operator |
| Work items per day (UTC) | 10 per factory | factory, capped by the operator |
| Runs per ticket | 10, retries included, baseline not | factory, capped by the operator |
| Rounds of rework | 2 | factory |
| AMP runs at once, over all factories | 3 | operator |

- What is over a limit waits. It is not lost and not marked as failed.
- The spend limit of $20 a month at Anthropic stays as the last stop. A limit in dollars per ticket follows as soon as AMP reports the cost of a run.

### Operation

- Python, one container image for the controller, started on the machine AMP runs on. It reaches AMP on the loopback address, as AMP's own CLI image does.
- State lives on GitHub and in one local volume. After a restart the controller reads both and goes on.
- A server later needs AMP on the same machine, and AMP's full mode needs KVM. The design assumes nothing about the maintainer's PC. Before the App's key moves to a server, the risk to GitHub releases has to be decided again ([ADR-0004](../adr/0004-github-app-and-its-key.md#decision)).

### The page

- A second, small container. It reads only from a read-only interface of the controller, which passes on run logs and platform numbers. So it needs no way to AMP, whose interface has no login and would let it start runs.

| Area | On the page | Details elsewhere |
|---|---|---|
| Factories | tickets, stages, rework, duration, cost once known | GitHub |
| Runs | running and ended, with the live log | none needed |
| Platform | health of the services, errors, denials, detected personal data, active alerts | Grafana |
| Model calls | a link | Langfuse |

- Reachable from the local machine only. Without AMP's monitoring it shows factories and runs.

### Evidence, roles, several approvers

- Each work item gets one versioned JSON record: issue and its text at the release, who released it and when, every run with its factory state, proof results, hashes of the patches, reviews, limits hit, and who merged which commit. A command exports records as files.
- Records hold facts and hashes. Full run logs stay in AMP.
- **Built now:** the record, its export and the check of who released the work.
- **Designed for, built later:** every action already names an actor and a role (`operator`, `approver`, `viewer`), and the number of approvals is a field that is `1` and not yet adjustable. Enforcing several approvers is GitHub's job through required reviews; the factory records them. This answers O8 of the [ISO 27001 vision](https://github.com/pmkDev/agent-microbox-platform/issues/102).

### Changes needed in AMP

Each is a ticket in the platform repository and makes sense for any caller:

1. Agent definitions for the roles, with their models.
2. Token usage and cost per run in the run interface.

### ADRs to write

The format and its extension key; foreman proposes, controller decides; the proof of a bug fix; the GitHub App and its key; the page behind the controller and the read-only use of Prometheus.

## Testing Decisions

A good test checks what a person on GitHub, an operator or an auditor can observe: labels, comments, pull requests, runs started, records. It does not check internal calls.

### Seams

1. **The controller between GitHub and AMP**, the highest. A fake GitHub and a fake AMP, both speaking HTTP; issues and run results go in, labels, comments, pull requests and started runs come out. Most stories are proven here, without a model and without cost.
2. **The real AMP** with the mock model and the scripted agent, on a runner with KVM: the controller's use of the run interface holds.
3. **A factory directory:** valid and invalid examples in, accepted or refused with a reason.
4. **The controller's read-only interface**, which the page is built on.

### Security properties that need a test

- A label set by an account without write access starts nothing.
- An issue edited after its release starts nothing.
- An issue that tells the foreman to skip the proof, merge or start other runs changes nothing beyond the allowed steps.
- A fix that changes the test, a protected path or a dependency is refused.
- A test that passes on the start commit is no proof, and neither is a check that was red before.
- The App's key appears in no log, comment, record, task or image.
- No request to GitHub merges or approves, in any scenario.
- The page's container can reach neither AMP nor GitHub, and its interface accepts reads only.

### Acceptance

With real Claude, both factories run end to end, and **the review factory reviews a real bug fix that the bugfix factory made**, in the platform's repository. Its metrics are visible on the page and its record can be exported.

## Out of Scope

- Other factories: triage, writing specs, features, dependency updates, documentation.
- Comparing models, scorers and benchmarks, and self-improvement.
- Login, roles and several approvers beyond their place in the design; other code hosts than GitHub.
- Running on a server or on Cloudflare. AMP's lite mode cannot run repositories yet ([#65](https://github.com/pmkDev/agent-microbox-platform/issues/65), [#66](https://github.com/pmkDev/agent-microbox-platform/issues/66)) and isolates less.
- Merging, and changes to CI workflows.

## Further Notes

### Order of work

1. The repository's skeleton with its rules and CI, and the loader for factory directories.
2. The controller with one path through everything: a labelled pull request gets a review comment.
3. The review factory, complete.
4. The bugfix factory: baseline and reproduction, then the fix and the draft, then rework.
5. The page.
6. The acceptance run.

The two changes in AMP can run in parallel; the agent definitions are needed before step 3 ends.

### Facts to verify during implementation

The first three got a ticket of their own, [#3](https://github.com/pmkDev/agent-microbox-factory/issues/3), which ends before the App gets write access to a repository that matters. The answers are in [docs/github-app.md](../github-app.md).

- That a GitHub rule can allow merging to the maintainer and Renovate and refuse it to the App, without breaking Renovate's automerge.
- That commits the App makes through GitHub's API count as signed, which both repositories require.
- How GitHub shows that an issue was edited after a label was set.
- What a ticket costs. The rough guess of $2 to $4 is not measured, and at ten tickets a day it would use up $20 within a day.
- Whether the machine carries three runs at once: a run may use up to 10 GiB of memory.

### Known limits this spec accepts

- Rust unit tests that sit in the source file they test are no test path. The reproducing test has to go into `tests/`.
- What a box cannot run, such as tests that need KVM, a cluster or Docker, proves nothing here. CI still runs it on the pull request.
- A test can fail for the wrong reason. The reviewer looks for that, and nothing proves it.
- Polling adds up to a minute, and nothing happens while the machine is off.

### Decided after the session

Not discussed in the grilling session, proposed with this spec and approved with it:

1. The label that requests a review of any other pull request is `ready-for-review`.
2. The operator allows three AMP runs at once over all factories, because of memory.
3. A fix may touch no test path at all, not only not the new test.
4. An issue that was edited after its release needs a new release.
5. One reviewer covers both questions, whether the fix does what the issue asks and whether it keeps the repository's rules.
6. The seams above.
