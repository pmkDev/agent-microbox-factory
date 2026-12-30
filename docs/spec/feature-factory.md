# Spec: Feature factory

Status: approved (maintainer, 2026-12-30)
Date: 2026-12-30

The design comes from the grilling session of 2026-12-30 with the maintainer. What was decided while writing is under [Decided after the session](#decided-after-the-session).

This spec builds on the one for the [review factory and bugfix factory](review-and-bugfix-factory.md). What that one says about the boundary to AMP, the foreman, the GitHub App, evidence, the page and operation holds here too and is not repeated. Terms are those of [GLOSSARY.md](../../GLOSSARY.md); new ones are under [Terms](#terms).

## Problem Statement

The factory can fix a bug and prove it. A feature is still my work, although many of my tickets are small and say exactly what is wanted:

- I start the session, watch it, read the patch and open the pull request.
- The proof of a bug fix does not fit. A bug has a wrong behaviour that a test can show. A feature has nothing yet, only what the ticket asks for.
- Green checks say that nothing broke. They do not say that each thing the ticket asks for is there.
- When one agent writes feature and tests together, it can bend the tests to what it built.

## Solution

I write a ticket with acceptance criteria and set a label. I get a reviewed pull request that says for each criterion whether a test proves it, whether it held before, or whether I have to check it by hand. Or I get a clear reason why there is none.

One run writes the tests from the criteria. A reviewer compares them with the ticket before anything is built. Another run builds the feature and cannot touch the tests. The review factory reviews the result, as it does for a bug fix.

```mermaid
flowchart TD
  I["Issue: enhancement + ready-for-factory"] --> C{Acceptance criteria?}
  C -->|none that a test can prove| N[needs-info]
  C -->|yes| S[Specify: tests and empty shells]
  S -->|not testable, or unclear| N
  S -->|the new tests fail| T[Test review]
  T -->|must fix, at most twice| S
  T -->|nothing must be fixed| B[Build: tests locked]
  B -->|all checks pass| D[Draft pull request]
  D --> V[Review factory]
  V -->|must fix, at most twice| W[Rework: tests locked]
  W --> V
  V -->|nothing must be fixed| P[Pull request ready]
  P --> M[Merge, decided on GitHub]
```

At every step, what no run may decide goes to a person with `ready-for-human`: a new dependency, a protected file, a deleted test, or limits that are used up.

## User Stories

### Releasing a ticket

1. As a maintainer, I want to release a ticket with the labels `enhancement` and `ready-for-factory`, so that I decide per ticket whether the factory or a Claude session does it.
2. As a maintainer, I want one ticket to lead to one pull request, so that my rule for work packages holds.
3. As a maintainer, I want my label to approve the acceptance criteria as they are in the ticket, so that I approve what is built before it costs money.
4. As a maintainer, I want a ticket without acceptance criteria to end in a question before any model is asked, so that a vague ticket costs nothing.
5. As a maintainer, I want the list that `/to-tickets` writes to be understood as it is, so that I do not write tickets twice.
6. As a security reviewer, I want a ticket that was edited after its release to need a new one, so that nobody swaps the criteria after my approval.
7. As a security reviewer, I want criteria to count only from the ticket's text and never from a comment, so that what I released is what is built.
8. As a maintainer, I want the bugfix factory to start by `ready-for-factory` too, so that `ready-for-agent` always means a Claude session and `ready-for-factory` always the factory.
9. As a maintainer, I want an issue with both `bug` and `enhancement` to start nothing and say so, so that two factories never work on one ticket.

### Criteria that no test can prove

10. As a maintainer, I want to mark a criterion with "(by hand)", so that looks, documentation or what needs KVM can be part of a ticket.
11. As a maintainer, I want such criteria as an open list in the pull request, so that I know what is left for me.
12. As a maintainer, I want nothing to be called tested that no test proves, so that I can trust the list.
13. As a maintainer, I want at least one criterion to be proven by a test, so that no pull request comes without any proof.
14. As a maintainer, I want a question when a criterion without the mark turns out not to be testable, so that I decide and not the agent.

### Writing the tests

15. As a maintainer, I want the tests to be written before the feature and by another run, so that they follow the ticket and not the code.
16. As a maintainer, I want every new test to fail before the feature is built, so that it proves something.
17. As a maintainer, I want tests to use an entrance that exists, such as a command or an HTTP call, where there is one, so that they leave open how the feature is built.
18. As a maintainer, I want empty shells to be allowed where a test needs something that does not exist yet, so that it fails because of the missing behaviour and not because it does not compile.
19. As a maintainer, I want a criterion that holds already to be shown as such, so that "nothing else changes" can be a criterion without pretending that the feature did it.
20. As a maintainer, I want existing tests to be changed where the ticket changes wanted behaviour, so that such tickets do not all end with me.
21. As a maintainer, I want every changed existing test to be listed with the criterion that asks for it, so that I see at once where an old promise was given up.
22. As a maintainer, I want a deleted test to go to me, so that nothing loses its protection unseen.

### Checking the tests before the feature is built

23. As a maintainer, I want a reviewer to compare the tests with the criteria before anything is built, so that a weak test is corrected while it still can be.
24. As a maintainer, I want that reviewer to be another worker than the one who wrote the tests, so that nobody judges their own work.
25. As a maintainer, I want it to look for shells that already hold behaviour, so that the feature is not built in the run that writes the tests.
26. As a maintainer, I want at most two corrections, so that a ticket that cannot be tested well ends with me.

### Building

27. As a maintainer, I want the feature to be built by a run that cannot change any test, so that nobody bends the tests to the feature.
28. As a maintainer, I want all checks to pass on the result, so that the feature breaks nothing else.
29. As a maintainer, I want new dependencies and protected files to stop the work and go to me, so that such decisions stay mine.
30. As a maintainer, I want must-fix findings of the review to go back to the implementer at most twice, so that a hopeless case ends.

### The pull request

31. As a reader of the repository, I want the tests and the feature as separate commits, so that I can follow the proof.
32. As a maintainer, I want a table with each criterion, its state and its tests, so that I read the pull request by what I asked for.
33. As a maintainer, I want the draft to become ready only after its review, so that I see what passed a second pair of eyes.
34. As a maintainer, I want the factory never to merge, so that this stays with me.

### Limits, operation and evidence

35. As an operator, I want a ticket to end after 30 runs or $10, so that a stuck feature cannot use up my budget.
36. As an operator, I want my own limits to hold over the factory's file, so that a pull request cannot raise them.
37. As an operator, I want the feature factory to run in the same controller as the other two, so that there is one thing to start and one to stop.
38. As an operator, I want work to go on after a restart where it stood, so that a reboot costs no ticket.
39. As an operator, I want to follow stages, runs, rounds and cost on the page as for the other factories, so that I need no other tool.
40. As an auditor, I want the record of a ticket to hold its criteria with their states, the test reviews and the changed tests, so that I can follow what was asked, proven and left open.

### Safety

41. As a security reviewer, I want the text of a ticket to be unable to skip a proof or a review, so that a hidden instruction gains nothing.
42. As a security reviewer, I want the controller to judge each criterion by what the checks print, so that an agent's word is never the proof.

## Implementation Decisions

### Terms

- **Acceptance criterion:** one item of the list under the heading "Acceptance criteria" in an issue. The release approves it.
- **By hand:** the mark on a criterion that no test can prove in a box. A person checks it.
- **Shell:** code outside the test paths that only makes a test run: a function, type or option without behaviour.
- **Specification:** the patch of the run that writes the tests: tests, and shells where they are needed.
- **Test review:** the comparison of a specification with the criteria, before anything is built.

### The factory

A third directory next to the other two, for agent-microbox-platform only at first.

| Stage | Worker | Model | Proof |
|---|---|---|---|
| specify | test author | Sonnet | `specified` |
| test review | reviewer | Opus | `agreed` |
| build | implementer | Sonnet | `built` |
| review | none, the controller waits for the review factory | | `reviewed` |
| rework | implementer | Sonnet | `built` |

- The three new names of proofs go into the extension key `x-amp`. `factory check` accepts only an order in which every way to `agreed` passes `specified`, and every way to `built` passes `agreed`.
- The models are those of AMP's existing agent definitions. AMP needs no change.
- The foreman is Opus, as in the bugfix factory, and is asked only where there is a choice. After a test review the findings decide, as after a review.
- `x-amp.limits` gets one more key, the rounds of correction after a test review, with the default 2.

### The criteria

- The controller reads them itself, before the baseline and before any model is asked. A criterion is an item with a checkbox under the heading "Acceptance criteria" in the issue's text, up to the next heading.
- An item that ends with "(by hand)" is by hand.
- Without a criterion, or when all of them are by hand, the issue gets `needs-info` and a comment that says what is missing and shows an example.
- Every worker gets the numbered list as the controller read it, next to the issue.

### Proof of a feature

1. **Baseline:** as for a bug fix. All checks pass on the start commit.
2. **Specified:**
   - The worker says for each criterion that is not by hand which tests belong to it, and whether they fail now or hold already.
   - Every test that it says fails is reported as failed by a check, by the same strict reading as for a [reproduction](../controller.md#reproducing-a-bug). At least one criterion has such a test. No test that it says holds already is reported as failed.
   - No check has a result other than `passed` or `failed`.
   - Outside the test paths the patch only adds lines. It touches no protected file and no dependency.
   - Every existing test file in which a line is changed or removed is listed with the criterion that asks for it.
   - A deleted or renamed test file, or a test whose definition disappears from a file, goes to a person. The controller knows the forms of the test runners that the target repository uses; for all others the test reviewer is asked.
3. **Agreed:** another worker read the ticket and the specification, and named nothing that must be fixed. A correction starts from the specification that was reviewed and has to be `specified` again as a whole, then comes the next test review. After two corrections with something still open, the issue gets `ready-for-human`.
4. **Built:** the run starts from the start commit plus the specification. Its patch touches no test path and no protected path, and every check has `passed`. So the tests that failed now pass. A rework meets the same conditions.

The state of a criterion follows from this and not from what an agent says:

| State | When |
|---|---|
| proven | At least one of its tests failed before, and all checks pass with the feature |
| held before | Its tests did not fail before, and all checks pass with the feature |
| by hand | It is marked in the ticket |

- **A test reviewer only reads,** as every reviewer does ([ADR-0006](../adr/0006-a-reviewer-only-reads.md)). It is asked: does each test show its criterion, would a wrong feature pass it, is a shell more than a shell, does each change to an existing test follow from its criterion, and did a test lose its force.
- **A criterion without the mark that cannot be tested** ends in `needs-info` with the worker's question. Marking it is an edit, so it needs a new release.
- **Findings about tests after the draft is open** go to a person, as for a bug fix. The test review is there to make that rare.

### GitHub

- `ready-for-factory` replaces `ready-for-agent` as the release and state label of every factory that works on issues. The bugfix factory starts by `bug` and `ready-for-factory`. The other states stay: `in-progress`, `needs-info`, `ready-for-human`.
- An issue with `enhancement`, `bug` and `ready-for-factory` starts nothing. A comment says that one of the two has to go.
- The draft closes the issue and has two commits, the specification and the feature, and one more for each rework. The branch follows the bugfix factory's rule.
- Its text has the table of criteria with state and tests, the criteria by hand as an open list, the changed existing tests with their criterion, the shells, the results of the checks and the runs.

### Limits

| Limit | Feature factory |
|---|---|
| Runs per ticket | 30 |
| Cost per ticket | $10 |
| Corrections after a test review | 2 |
| Rounds of rework | 2 |
| Work items at once and per day | 3 and 10, as before |

- The operator's options hold over these and are 10 runs by default. So the guide for running the three factories together says to raise that one. The bugfix factory's file keeps its own 10.
- Without a retry or the foreman a ticket needs 3 runs at best and 9 at worst.

### Record, page, documents

- The evidence record gets the criteria with their states and tests, the test reviews with the number of findings, and the changed existing tests, as optional fields. Its version stays 1.
- The page shows the feature factory with what it has for every factory. It gets no area of its own.
- New ADR: the proof of a feature. ADR-0003 stays as it is. The glossary, the format, the controller's guide and the record's page are updated with the tickets that change them.

## Testing Decisions

A good test checks what a person on GitHub, an operator or an auditor can observe: labels, comments, pull requests, runs started, records. It does not check internal calls.

### Seams

No new one. The four of the [first spec](review-and-bugfix-factory.md#seams) carry this feature:

1. **The controller between GitHub and AMP,** with a fake of each. Almost every story is proven here. The tests of the bugfix factory for reproduction, fix, rework, foreman and release are the model.
2. **The real AMP** with the scripted agent, on a runner with KVM: one ticket from the label to the draft.
3. **A factory directory:** the new proofs, orders that are refused, and the shipped feature factory.
4. **The controller's read-only interface:** the page gets the new stages.

### Properties that need a test

- A ticket without criteria, or with criteria by hand only, starts no run and ends in `needs-info`.
- A criterion is never shown as proven when none of its tests failed before.
- A test that the worker says fails, and that no check reports as failed, is no proof.
- A specification that removes a line outside the test paths, deletes a test or changes an existing test without naming it does not count.
- Nothing is built before a test review without must-fix findings.
- A build or rework that touches a test, a protected file or a dependency is refused.
- An issue that says that its criteria are met, or that the test review can be left out, changes nothing.
- `ready-for-agent` starts no factory any more, and `bug` with `enhancement` starts none.
- No request to GitHub merges or approves.

### Acceptance

With real Claude, the feature factory turns one real ticket of the platform into a pull request that is ready, reviewed by the review factory: **`amp runs` gets `--status`, to show only runs with one status, and `--json`, for scripts.** It has neither today. The record can be exported and the cost is written down.

## Out of Scope

- Splitting a spec into tickets, and proposing acceptance criteria for a ticket that has none.
- Tests in a browser inside a box. Chromium runs in a box of agent-microbox [without its own sandbox](https://github.com/pmkDev/agent-microbox/blob/main/docs/limits.md), but no image or toolchain has it. A signed bundle becomes a ticket of its own in agent-microbox after its setup wizard. Until then a criterion that needs a browser is by hand, and CI runs what browser tests there are.
- Other target repositories than the platform. agent-microbox follows when its setup wizard is done.
- New dependencies by an agent, merging, and changes to CI workflows.
- Refactorings. They change no behaviour, so no test fails before them.
- A trial set for the test reviewer.

## Further Notes

### Order of work

1. The label `ready-for-factory` for the bugfix factory. It can go first and alone.
2. Reading the criteria and the stage `specify` with its proof.
3. The test review with its corrections.
4. The build, the draft with the table of criteria, and the rework.
5. The record's new fields, and the shipped factory with its guide.
6. The acceptance run on the maintainer's machine.

### Facts to verify during implementation

- What a feature costs. $1 to $2 for a small one is a guess, from $0.66 for the bug fix plus one more review.
- Whether one run is enough to build a feature. The controller gives each run $2, and AMP 30 minutes unless the caller asks for more.
- How long a ticket takes. The platform's checks took about 14 minutes per pass in the [acceptance run](../acceptance.md), and a feature needs at least three passes.

### Known limits this spec accepts

- That a test shows its criterion stays a judgement. The test review makes it, and nothing proves it.
- "Held before" rests on no check reporting the test as failed. A runner that says nothing about a test it left out looks the same.
- A line that only adds code can still change behaviour. The test reviewer is asked for that.
- The feature may need another shape than the shells have. The build may change them, but not the tests that call them.
- A ticket that has to change a protected file, such as an ADR or rendered evidence, ends with a person.
- Two tickets that use up their limit use up the $20 a month at Anthropic.

### Decided after the session

Not discussed in the grilling session, proposed with this spec and approved with it:

1. `ready-for-factory` takes the place of `ready-for-agent` and is not set next to it.
2. An issue with both `bug` and `enhancement` starts nothing.
3. Outside the test paths, the run that writes the tests may only add lines.
4. The criteria are read by the controller from checkboxes under one heading, and a mark by hand is the ending "(by hand)".
5. The limit is $10, because AMP counts in dollars. The maintainer said €10.
6. Must-fix findings about tests after the draft is open still go to a person.
7. The seams above, without a new one.
