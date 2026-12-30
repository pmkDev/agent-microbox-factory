# The controller

The controller is the program that carries out a factory: it finds work on GitHub, has it done by [AMP](https://github.com/pmkDev/agent-microbox-platform) and says on GitHub what came of it. It runs as one container next to AMP.

**A review is a text by an agent, not a check.** Nothing that the author of the pull request wrote runs while it is made ([below](#what-an-author-can-do)), but what the author wrote is what the agent reads, and it can be talked into missing something.

**It carries out three kinds of factories:** one that reviews pull requests, one that [reproduces a bug](#reproducing-a-bug) with a test and, if its blueprint says so, [fixes it](#fixing-a-bug) and [reworks the fix after its review](#rework-after-a-review), and one that [writes the tests for a feature](#writing-the-tests-for-a-feature) before there is one, has them [reviewed](#reviewing-the-tests-of-a-feature), [builds it](#building-a-feature) and reworks it in the same way. This repository has one of each in [`factories/`](../factories).

## What it does

```mermaid
sequenceDiagram
  participant G as GitHub
  participant C as Controller
  participant A as AMP
  loop every minute
    C->>G: open pull requests?
  end
  G-->>C: one has the factory's label
  C->>G: who set it, and may they write?
  C->>G: its patch, and its commit with git
  C->>A: the commit as a git bundle, a task
  A-->>C: the run has ended, its patch
  C->>G: a review of that commit
```

1. **It asks GitHub every minute** for the open pull requests and issues of the factories' repositories. Nothing calls it, so it needs no open port.
2. **A label starts work when somebody with write access set it** ([below](#release)). The factory's own drafts need none. Each commit of a released pull request gets one review. When several automations of a factory fit, the first by name gives the prompt, and one with labels comes before one without.
3. **The run gets** the commit's files without their history, and a task: the worker's prompt, its [skills](factory-format.md#skills), the prompts of the stage and of the automation, the repository's rules, the issues that the pull request closes, its title and its patch. The rules are `AGENTS.md`, or `CLAUDE.md` when there is none, from the branch that the pull request goes to, so that it cannot change them for its own review. Of an issue it is the title and the text, of the first five issues that GitHub names, without those of another repository. The author's description and all comments are left out. For an issue see [below](#reproducing-a-bug). Claude Code starts in its safe mode and without the settings of a project, so it takes no hooks, settings, instructions or tools from the pull request's files (`.claude/`, `CLAUDE.md`, `.mcp.json`). A reviewer can read and search the files and write its findings, but start no program. A run ends when it has cost $2. That limit is fixed. For a whole work item there is [another one](#cost).
4. **The run ends**, and the controller posts the findings, or why there are none. It does not repeat a run that failed; a new release does.

Every review is a comment. There is no code that approves, asks for changes or merges.

What happened to each work item, up to its merge, is kept in one file, its [evidence record](evidence-record.md). `factory export` copies them.

| Said on the pull request instead of findings | Why |
|---|---|
| The patch is too large | A task has at most 64 KiB in AMP: the prompts, the skills with their packed files, the rules, the issues and the patch together. |
| AMP refused the run | For example because it has no agent definition of this name. |
| The run ended as `<status>` | It failed; the [status](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#statuses) is AMP's. `unknown_run`: AMP restarted and forgot it. |
| Another model answered than the factory names | The worker's `model` is compared with what AMP saw. When AMP does not know, the findings are posted and the review says so. |
| The mock model answered | AMP was switched to it between the check and the start. |
| The run left no findings | The file is missing or breaks the schema below. It is also missing when the repository's `.gitignore` hides `.factory/`. |
| The findings are too long for GitHub | GitHub takes 65,536 characters. |
| The text holds something that looks like a credential | It is not posted. |

When GitHub or AMP does not answer, is overloaded or, in AMP's case, was killed, the controller tries again a minute later.

## Reproducing a bug

An issue with `bug` and `ready-for-factory` gets a test that provably fails because of the bug, or a question ([ADR-0003](adr/0003-proof-of-a-bug-fix.md)). It works on the newest commit of the default branch, in at least two runs:

1. **The baseline:** the checks in the repository's `.amp.toml`, before anything is changed. AMP's agent `scripted` triggers them, so no model is asked. All have to pass. AMP cuts long output; should its answer still be over 10 MiB, the controller cannot read it and the work ends here, too. The result is kept for the commit and serves every issue there. When it stops the work, a later release lets them run again.
2. **The reproduction:** the worker gets the issue's title, its text and the comments of people with write access, as they were when the work began. It writes one test and says what came of it in a [file](#the-reproduction-file). AMP runs the checks again, with its patch.

The controller itself judges the proof, by what its own git makes of the patch. All of this has to hold:

- The patch touches [test paths](factory-format.md#in-factoryyaml) only, and no protected file among them.
- At least one check has `failed`. None has a result other than `failed` or `passed`.
- A failed check says that the new test failed: it printed the test's name in a line that also marks a failure, as test runners do (`FAILED`, `not ok`, `✖` and the like). A line of the patch, as a formatter shows it, does not count, nor does the name in quotes, as in a linter's message. A check whose output shows the agent's own file, `.factory/reproduction.json`, says nothing about the test.
- The name is in a line that the patch adds, and it is not the name of a file in the patch.
- The patch adds nothing that looks like a credential, and touches no submodule. The files that it changes have at most 20 MiB, before and after it together.

**The labels** say how it stands. One replaces the other; `bug` and all others stay.

| Label | When | The comment |
|---|---|---|
| `in-progress` | From the first run to the end of the work, while the draft waits for its review and is reworked too. | none |
| `needs-info` | The worker wrote no test, or its test passes on this commit, and nobody chose another step. Or the foreman asks. | What was tried, and a question. |
| `ready-for-human` | Everything else: the pull request is ready to be merged, or a draft needs a person, the bug is reproduced and the blueprint has no fix for it, a fix touches a file that it must not, a check is red already, the repository has no checks, the patch touches other files, a check did not come to an end, or the run failed. | A report, with the test and the end of what the checks printed. |
| none of them | A person merged the pull request before the work on it was over. | That the factory does nothing more. |

**To let the factory work on it again,** say in a comment or in the issue's text what is new, and set `ready-for-factory` again. The comments of people without write access are not read, so repeat what matters in them. A release while the work is going on is taken up after it, also when it is for another factory.

That a test fails for the reported reason stays a judgement: read it. The controller goes by what a check prints, and a program can print anything: a test that prints another one's name can deceive it. In doubt it says that nothing is proven.

**When there is no proof,** the [foreman](#the-foreman) chooses how to go on, unless it is the one who wrote the test.

## Writing the tests for a feature

A ticket with `enhancement` and `ready-for-factory` gets tests that provably fail before the feature exists, or a question ([ADR-0007](adr/0007-proof-of-a-feature.md)). Then the tests are [reviewed](#reviewing-the-tests-of-a-feature) and the feature is [built](#building-a-feature), if the blueprint has stages for that. Otherwise the work ends with a report for a person.

**The controller reads the acceptance criteria itself,** from the text that was released:

```markdown
## Acceptance criteria

- [ ] `shop list --sold` shows only what is sold
- [ ] Without the option the list stays as it is
- [ ] The help text is easy to understand (by hand)
```

- A criterion is an item with a checkbox under a heading `Acceptance criteria` of any level, up to the next heading. The paragraphs and items below an item are part of it, a block of code is not, and an item with its own checkbox is a criterion of its own.
- An item that ends with `(by hand)` is for a person. No test is asked for it, and it is never called tested.
- Whether a box is ticked says nothing. Comments on the issue hold no criteria.
- What GitHub shows is what counts, so a parser of Markdown reads the text: nothing in an HTML comment or a block of code is a criterion. When something may hide a part of the text, or the list can be read in two ways, no criterion counts at all. That is so with a footnote, a block of code without its end, very deep nesting, with a table, an image, a link with a definition or a title, a box without text or a box in indented code between the heading and the next one, and with HTML other than closed comments and plain tags such as `<details>` and `<br>`. That includes a placeholder such as `<name>` outside of backticks.
- Without a criterion that is not by hand, no run starts, and the ticket gets `needs-info` with an example. That waits for no limit and not for AMP.

After the [baseline](#reproducing-a-bug), the worker gets the issue and the numbered criteria. It writes the tests and says in a [file](#the-specification-file) which belong to which criterion, and whether each fails now or holds already. AMP runs the checks with its patch. All of this has to hold:

- Every criterion that is not by hand has at least one test, and there is nothing about any other.
- At least one check has `failed`. None has a result other than `failed` or `passed`.
- Every test that is said to fail is reported as failed by a check, read as strictly as for a [bug](#reproducing-a-bug). At least one criterion has such a test.
- No test that is said to hold already is in a line of a failed check that marks a failure. Here a doubt counts against it.
- The patch adds a line with the name of every test, in a test path. None has the name of a file or a folder in the patch.
- Outside the test paths the patch only adds lines. So it can add a shell, for example a function without the behaviour, and cannot change what is there.
- Every file with tests that was there and of which a line is changed or removed is named with the criterion that asks for it. No other file is named.
- No file with tests is deleted, renamed, moved out of the test paths or turned into something else, no binary one is changed, and no test is gone from its file.
- The patch touches no protected file and adds nothing that looks like a credential.

A patch that touches a protected file, or that breaks the last rule but one, goes to a person at once, also when it changes code in a way that it may not. A patch whose answer cannot be read, or that has more in `.factory/` than the answer, is refused before anybody looks at the rest. When the worker says that a criterion cannot be tested, the ticket gets `needs-info` with its question at once: only a person can change a criterion, and an edit needs a new release. Everything else that proves nothing goes to the [foreman](#the-foreman), as for a bug. When it is proven, the tests are [reviewed](#reviewing-the-tests-of-a-feature) if the blueprint has a stage for that. At the end the ticket gets `ready-for-human` with a report: each criterion with its tests, the changed tests with their criterion, the patch and what the checks printed.

**When a test is gone:** the controller compares the names of the tests in the changed parts of a file, before and after. It reads the lines that define a test for pytest and unittest (`def test…`, `class Test…` and classes of a `TestCase`), for Rust (a function below an attribute such as `#[test]`; where that would stand above what the patch shows, a renamed function counts as a test that is gone) and for Vitest and its relatives (`it("…")`, `test("…")`, `describe("…")`, also with `.each` or `.for`, where the name comes after the table; with `.skip` or `.todo` it counts as gone). A test that moves to another file is gone from its own, too. The controller does not notice:

- a test whose name stays and that checks less, or something else
- a mark that skips a test, such as `@pytest.mark.skip` or `#[ignore]`, a comment around it, or `.only` on another one
- a definition in another form, for example a name that a program puts together, a test and its attribute on one line, an attribute over several lines, a test in a comment block, or another language
- a test that nothing runs any more although its lines are there: a Rust file without its `mod` line, a function inside of another one, a class that no longer inherits its tests
- a case that is taken out of a table or a list of parameters

It shows every changed file with its criterion, so read these.

**What the proof does not show:** the controller knows a test by its name only. A name that two tests share, that of a class around them, or one that stands in the message of another test that fails can deceive it. Lines that are only added can still weaken a test that was there, for example with a mark that skips it. No program notices that, and its file is not among the changed ones. Read the tests.

**An issue with both `bug` and `enhancement`** starts nothing in any factory, and a comment says so once. When one of the two is removed, the release holds and the work starts.

## Reviewing the tests of a feature

A stage with the proof `agreed` comes after one with `specified`. Another worker compares the tests with the ticket, while they can still be changed:

1. **The reviewer only reads** ([ADR-0006](adr/0006-a-reviewer-only-reads.md)). It gets the files with the tests on top, without what configures a run in AMP, and can start no program. Its task has the issue, the criteria with their states and tests, the changed tests with their criterion, and the patch.
2. **It is asked** whether each test shows its criterion, whether a wrong feature would pass it, whether a shell is more than a shell, and whether a change to a test that was there follows from a criterion and leaves it its force.
3. **Its findings decide,** in the [same file](#the-findings-file) as those of a pull request. Without any that must be fixed, the tests are agreed, and [the feature is built](#building-a-feature) if the blueprint has a stage for that. The foreman is not asked, and nothing that an issue says leaves the review out.
4. **A finding that must be fixed starts a correction:** a new run at the stage with the proof `specified` that the review leads to. It starts from the tests that were reviewed, with the findings in its task, and may change what the earlier run added. Both together are judged by [all the rules](#writing-the-tests-for-a-feature) as one patch for the start commit. Then comes the next review. When the worker finds only now that a criterion cannot be tested, the ticket gets `needs-info` with its question.
5. **After two corrections** with something still to be fixed the ticket gets `ready-for-human` with the open findings. A factory can set another number (`correctionRounds`); 0 hands the first findings to a person.

A review without a findings file that can be read is none, and a correction that proves nothing changes nothing about the tests before it. Except for a question, the [foreman](#the-foreman) can then ask for another attempt.

## Building a feature

A stage with the proof `built` comes after one with `agreed`. Its worker starts from the start commit plus the tests and shells that were agreed, and builds the feature. The rules are those of a [fix](#fixing-a-bug): no test path and no protected file is touched, no dependency is added, and every check has `passed`. So what failed before now passes. A failed attempt goes on as after a failed fix, from the same tests.

**The state of each criterion** follows from that, and not from what an agent says:

| In the draft | When |
|---|---|
| proven | At least one of its tests failed before the feature, and every check passes with it |
| held before | None of its tests failed before, and every check passes with the feature |
| by hand | It ends with `(by hand)` in the ticket. Nothing shows it, and nobody claims it |

**The draft** is like [that of a fix](#fixing-a-bug), with these differences:

- Its first commit is the specification, its second the feature.
- Its text begins with `Closes #<number>` and has a table of the criteria with state and tests, the criteria by hand as an open list, the changed tests with the criterion that asks for them, and the files with shells.
- A long text is cut in the table. The ticket has the whole one. When the draft would be too long for GitHub, it leaves out what the agents say, then cuts the criteria further and gives only the number of their tests.

**What the proof does not show** is what no test looks at: a feature can pass every test and do something else besides. It is also not shown that a test which the specification names was run again. As with a fix, a change to how the tests are run can leave it out, so name such files in `protectedPaths`.

## Fixing a bug

A stage with the proof `fixed` comes after one with `reproduced`. Its worker starts from the same commit plus the test that was proven, and changes the code. AMP runs every check again with its patch. The controller applies the patch with its own git and judges what that changes, not what the patch says about itself:

- The fix touches no test path. That holds for the new test and for every other one.
- It touches no [protected file](factory-format.md#in-factoryyaml): none of the factory's own list, no lockfile, no file that names dependencies.
- Every check has `passed`.
- It changes something, and nothing in `.factory/` but the worker's answer. It touches no submodule, adds nothing that looks like a credential, and changes files of at most 20 MiB, before and after it together.

A fix that touches a test or a protected file goes to a person at once. After any other failure [the foreman](#the-foreman) chooses. The new attempt starts from the test again, not from the failed fix.

**When all of it holds,** the controller opens a draft pull request into the default branch:

| Part | |
|---|---|
| Branch | `factory/issue-<number>-<hash>`, a new one for each release |
| First commit | the test, on the commit that all runs started from |
| Second commit | the fix |
| Text | `Fixes #<number>`, the proof with its runs, the result of each check, and what the worker says about its fix |

- **The commits hold what was proven.** The controller works out the id of all files after each commit from the patches of the runs. If GitHub comes to another one, there is no draft.
- **GitHub makes and signs the commits.** Nothing is pushed with git. A branch is only ever added to, and only one that this work made.
- **A review factory takes it from there** by itself, if it has an automation for [the factory's own drafts](#release). Whether the work waits for that review is up to the blueprint: with `to: end` after the fix it ends here.
- **No draft without the proof.** There is also none when somebody without write access changed the issue after its release, because the review would go by the new text, none when a commit changes more than 30 files or adds a credential in a file that is no text, and none when GitHub refuses it. Then the comment on the issue says why, and in which runs AMP has the patches. When the change to the issue came while the commits were made, their branch stays.

**What the proof does not show:** a fix can change how the tests are run, for example in a `pytest.ini` outside the test paths, so that the new test no longer runs. Name such files in `protectedPaths`, and look for them when you read the draft.

**Before you merge a draft,** know that its text holds what the worker says about its fix, word for word. Where a repository takes the text of a pull request as the message of the commit, words like "closes #7" or "[skip ci]" in it count on the default branch. Choose another message in the repository's settings ([docs/github-app.md](github-app.md#create-the-app)).

## Rework after a review

When the stage with the fix leads to one with the proof `reviewed`, the work goes on after the draft is open. The same holds for a [feature](#building-a-feature), whose rework is a stage with the proof `built`: what is said here of the fix is true of the feature.

```mermaid
flowchart TD
  D[Draft] --> W{Review of its newest commit}
  W -->|nothing must be fixed| R[The controller marks it as ready]
  W -->|something outside of tests must be fixed, rounds left| K[Rework: a run, all checks]
  K -->|proven| C[One more commit] --> W
  K -->|not proven| F[Foreman, as after a failed fix]
  W -->|only tests must be fixed, or no rounds left| P[ready-for-human, still a draft]
  W -->|no review in time| P
```

1. **The controller reads the review from GitHub.** The two factories know nothing of each other, so each also works alone. Only a review counts that this GitHub App wrote about the newest commit of the draft, and the last one of these. What a person or another app says there starts nothing.
2. **The review decides, not an agent.** Without a finding that must be fixed the draft becomes ready. Optional findings stay on the pull request for people.
3. **A rework is a new fix on top of the draft.** Its worker gets the files of the draft, the issue and the findings that must be fixed, but not those in the test paths. It has to prove [the same as the fix](#fixing-a-bug): no test, no protected file, every check passes, judged by what the controller's own git makes of the patch.
4. **A finding in a test goes to a person,** because no rework may change a test. When every finding that must be fixed is in the test paths, no rework starts: the issue gets `ready-for-human` at once, with the findings, and the draft stays a draft. When only some are, a rework gets the others, and its comment says that there were more. Then the next review decides alone: when it does not name the test again, the draft becomes ready, so read that comment before you merge. Whether a finding is in a test is decided by the file that it names.
5. **A proven rework becomes one more commit on the same branch,** made and signed by GitHub, with a comment on the pull request that has its proof. Nothing is overwritten. Then the next review follows.
6. **After two rounds** with something still to be fixed the issue gets `ready-for-human`, with the open findings, and the draft stays a draft. A factory can set another number (`reworkRounds`); 0 hands the first findings to a person.

**The findings are information.** Their author, a model, read code and an issue that anybody may have written. The worker is told so, and whatever they ask for, a rework that touches a test or a protected file is not pushed.

**The factory lets go** and says why on the issue, when

- somebody else has pushed to the branch. What they pushed stays, and the comment names the run whose patch was not pushed;
- a person merged or closed the pull request, or marked it as ready. A run that is going on ends first, and its result is not used;
- there is no review within 24 hours (`--max-review-hours`), or the review came to no result, for example because its run failed;
- the branch is set back to an earlier commit of the factory, and stays there as long;
- GitHub refuses to add the commit or to mark the draft as ready, or fails as long at the latter.

**While it waits** no run is going on, but the issue still counts as one that is in work, for the [limit](#limits) of them. The time to wait begins anew after a restart, after `factory resume`, and when AMP is back with a real model, because the review had to wait then, too.

**A draft that is left behind** stays open. A new release of the issue makes a new branch and a new draft, so close the old one.

## The foreman

A blueprint can have several stages. Where there is more than one way on, the factory's foreman, an agent, chooses ([ADR-0002](adr/0002-foreman-proposes-controller-decides.md)). It proposes, and the controller decides:

```mermaid
flowchart TD
  R[A run at a stage has ended] --> P{Proven?}
  P -->|yes, one way on| N[Next stage, or the end]
  P -->|yes, several ways| F[Foreman]
  P -->|no| F
  F -->|an allowed step| D[The controller carries it out]
  F -->|anything else| A[It is asked once more, with the reason]
  A -->|an allowed step| D
  A -->|anything else| H[ready-for-human]
```

| Step | Allowed | What happens |
|---|---|---|
| `stage` | After a proven stage: those that its `to` names. Otherwise the same stage again, also for a rework. | A run at that stage, with the task that the foreman wrote. |
| `end` | After a proven stage whose `to` names `end`. | The result is posted. |
| `ask` | always | `needs-info`, with the foreman's question. |
| `give_up` | always | `ready-for-human`, with its reason. |

- **It never judges a proof.** The controller has done that before, and offers what follows from it.
- **It gets** its worker's prompt and skills, the prompt of the automation, the issue as every worker gets it, the results so far, and the steps that are allowed now. When there is no room for all results, the oldest are left out; without room for the last one the work ends.
- **It works in a box** as the reviewer does: it can read the files of the commit, start no program, and reach neither GitHub nor AMP. AMP runs no checks after it.
- **Its task for the next run** is added to what the worker is told at that stage and replaces none of it. The run begins with the same files as the first one at that stage and has to prove the same.
- **Its runs count** for the [limit of a work item](#limits). It is asked, also for the second time, only when two runs are left: its own and the one it can choose. Otherwise the work ends.
- **It is not asked** where there is one way on, after a review of a draft or of tests (the findings decide), after a run of its own (nobody judges their own work, so a factory with one worker has no choice to make), when a patch touches a protected file or a fix a test, when another model or the mock model answered, and when the operator stopped the run. The work ends then.

**When the work ends, people get** the last result, or the last proven one if a later stage proved nothing more, and the comment names its run. Below a test without a proven fix they get the last fix that was tried. When the two are long, or that one holds something that looks like a credential, they get only why it failed.

What an issue tells the foreman to do changes at most which of these steps it proposes and what it writes into the task. Its reasons are in the [evidence record](evidence-record.md).

### The step file

The foreman writes one file, `.factory/step.json`, and the controller discards the rest of the patch:

```json
{
  "schemaVersion": 1,
  "decision": "stage",
  "stage": "reproduce",
  "task": "Call price() with an empty basket. The first attempt never emptied it.",
  "reason": "The issue is about an empty basket, and no attempt had one."
}
```

`stage` and `task` belong to the decision `stage` only, and `question` to `ask`. A file that is missing or breaks the schema counts as a proposal that is not allowed, and so does a run that failed. The schema is [`step.schema.json`](../packages/factory/src/factory/schemas/step.schema.json).

## Release

The label is the release: it says that the work may cost money. An issue is released by `ready-for-factory`, together with the label that says which factory, such as `bug`. `ready-for-agent` starts no work on an issue: it hands the issue to a Claude session. The factory leaves that label alone, so do not set both.

The controller asks GitHub who set each label that a trigger needs, and what right that account has now.

| | Starts | Otherwise |
|---|---|---|
| Every needed label was set by a person who may write to the repository | yes | A comment says so, once. An app never counts, whatever its name. |
| Issue: neither title nor text was changed since the last of these labels | yes, as it is then | If the work is not begun, a comment asks for a new release. A change in the same second counts as one after it. |
| Pull request from a branch of the repository itself | yes, and so does each later commit | |
| Pull request from another repository, a stranger's | at the released commit only | A later commit, a new title, another text and another base need a new release, unless the work at this commit is begun already. A comment says so, once for each release. |

**The factory's own drafts need no label:** a person has released the issue behind them. An automation with the event `pull_request_opened` starts a review of a pull request, and of each new commit in it, while all of this holds:

- this GitHub App opened it, as GitHub says;
- it is a draft;
- its branch begins with `factory/` and is in the target repository itself.

No other app and nobody from outside meets these. A release label that somebody without write access set there changes nothing. Who may write to the repository can push to such a branch; the [rule for branches](github-app.md#the-rule-for-branches) leaves these open. A label from a person with write access gets another review of the same commit.

**Renovate's pull requests are never reviewed,** also not with a label, and nothing is said there. They are those of the account `renovate[bot]`.

**A new release** is to remove the label and set it again. It also starts work again that has ended, for example a review of a commit that has one.

**The issues that a pull request closes** belong to what was released. One whose title or text somebody without write access changed after the release, or opened only then, or an app, is left out, and the reviewer is told so. GitHub names only the last one who edited a text. For the factory's own draft the release is the moment it was opened.

**Which commit of a stranger was released:** GitHub does not tell when a commit arrived. So the controller takes the newest one if nothing at all has happened to the pull request since the label, and remembers it. When it first looks after something has happened, it asks for a new release rather than guess. One gap is left: GitHub's times are whole seconds, so a push in the very second of the label is not noticed. The review names its commit.

## What an author can do

A program that runs in the reviewer's box can write the findings. So for a review none runs that the author of the pull request wrote ([ADR-0006](adr/0006-a-reviewer-only-reads.md)):

- **AMP installs nothing and runs no checks.** It gets the commit's files without `.amp.toml` and `.microbox.toml` at the root. For a commit that has one of them the controller makes another one, whose id AMP shows as the run's start commit. A change to these files is in the patch that the reviewer reads.
- **The reviewer starts no program**, no test and no git either: Claude Code gets the tools `Read`, `Grep`, `Glob` and `Write` only. The price is that it cannot try out what it suspects. Tests are the work of the repository's CI.

This holds for every pull request, whoever opened it. It does not hold for a worker with the agent `scripted`, whose task is a program of the factory's own: what that starts is up to its author.

What remains is the text: a title, a patch, a file or an issue can try to talk the reviewer into a mild judgement. A worker's run on an issue starts from the default branch, with that branch's `.amp.toml` and all tools; the foreman's has neither.

## Limits

| Limit | Default | In `factory.yaml`, `x-amp.limits` | The operator's option |
|---|---|---|---|
| Work items in work at once, for each factory | 3 | `workItemsAtOnce` | `--max-work-items-at-once` |
| Work items on one UTC day, for each factory | 10 | `workItemsPerDay` | `--max-work-items-per-day` |
| Runs for one work item, without the baseline | 10 | `runsPerWorkItem` | `--max-runs-per-work-item` |
| [Cost](#cost) of one work item, in US dollars | none | `dollarsPerWorkItem` | `--max-dollars-per-work-item` |
| Runs in AMP at once, over all factories | 3 | | `--max-amp-runs` |
| [Corrections](#reviewing-the-tests-of-a-feature) after a review of the tests | 2 | `correctionRounds` | |
| [Rounds of rework](#rework-after-a-review) after a review | 2 | `reworkRounds` | |
| Hours that a draft waits for its review | 24 | | `--max-review-hours` |

- **The lower one of the two holds.** The operator's options have the same defaults, so a factory's file alone can lower a limit but not raise it. Corrections and rounds of rework are the exception: the runs and dollars of the work item bound them.
- **For the feature factory raise one of them:** `--max-runs-per-work-item 30`. A ticket needs 9 runs at worst without a single retry, and with 10 the work can end before the draft. The bugfix factory keeps its own 10. The feature factory brings its limit in dollars itself.
- **What is over a limit waits,** the oldest release first. The log says why, and nothing is said on GitHub. Only a work item whose own runs, dollars, rounds or hours are used up ends, with a review or comment that says so.
- **A run counts** from its start, also when AMP did not answer and does not know it later. A start that AMP refuses does not count.
- **The baseline** counts as a run in AMP, but not as one of the work item: it costs no model call.
- **All factories of one AMP belong into one controller,** because it counts only the runs it started itself.

**The mock model:** while it answers in AMP, work waits, unless the operator starts the controller with `--allow-mock-model`. It also waits while AMP does not know its model or is in a [switch](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#operations) that is not complete. A result is not used when AMP says that the mock model answered. When AMP cannot tell, for example after most switches during a run, the result is posted and says so.

## Cost

AMP says [what a run used and what that cost](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#usage). The cost of a work item is the sum of its runs that have ended, the baseline and the foreman's included. It is on [the page](page.md) and in the [evidence record](evidence-record.md).

- **It is AMP's estimate** at list prices, not a bill. [What it leaves out](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/limits.md#limits-of-a-runs-cost) can make a run cost more.
- **"At least"** stands before a cost when AMP may have missed something.
- **"Unknown"** is the cost of a run when AMP has no price for a model, does not know what answered, or no longer knows the run. It makes the whole sum unknown, never 0.
- **A start of which AMP knows no run** makes the sum an "at least": AMP forgets its runs when it restarts, so there may have been one.

**The limit in dollars** is off until a factory or the operator sets it. Before each run of a work item the controller looks at what its runs have cost so far:

| Cost so far | |
|---|---|
| below the limit, also with "at least" | The run starts. |
| at the limit or above it | No other run. The work ends in `ready-for-human`, with what came of it so far. |
| unknown | The same: a limit that cannot be checked does not count as kept. |

It holds between two runs only: one that is going on can go beyond it, and its result is still used. So the work can cost more than the limit, by what its last run costs. An issue that is released again is another work item and begins at 0.

## Which version did it

The draft of a pull request, the comment for each rework, each review and each result on an issue have a line like this below their text:

> _Factory `<fingerprint>`, controller 0.1.0 (commit `<commit>`)._

In [free mode](versions.md#safe-mode-and-free-mode) a warning stands above it.

- **The [fingerprint](factory-format.md#fingerprint)** is that of the factory's files when the work item began. An issue in work keeps the instructions that it began with, so it also keeps the fingerprint when the files change meanwhile. Work that began with a controller from before this line says "with an unknown fingerprint".
- **The controller's version** is that of its package and the commit that its image was built from ([Running it](#running-it)). It is the controller that wrote the text. The [evidence record](evidence-record.md) names the one that started each run, because a controller can be replaced while the work goes on.
- **Without the commit it says "commit unknown"** and guesses nothing. `-dirty` behind the commit says that the checkout had changes or new files that were not committed. The controller cannot check what was given at the build.

`factory --version` says the same version.

## Restart and stop

**A restart** costs nothing. The controller writes each step into its state directory before it takes it, and goes on from there: a run that was going on is awaited, a result that was not posted is posted. That holds also for the work of a factory that is no longer named at the start. A run that AMP no longer knows counts as failed. Without the state directory it still repeats no review of the same release, but an issue that was in work keeps `in-progress` until somebody releases it again, and it forgets the runs that are going on and how many work items the day has had, and the evidence records are gone. It does not start with a state that it cannot read, and it ends, with the reason, when it cannot look up whether it was stopped or whether a work item has a record.

**Ending the controller**, by Ctrl-C, SIGTERM or closing its terminal, stops no run in AMP: the next start goes on with it. Under `nohup` the controller stays when its terminal is closed.

**Stopping everything** is one command. It ends every run of the factories in AMP, and nothing starts any more, also after a restart:

```sh
docker exec factory factory stop
docker exec factory factory resume   # work can start again
```

When the container is not up, the same works with `docker run`, with `--network host`, `--user` and the state directory as below. If AMP does not answer, the command ends with 1; the controller goes on trying. A work item whose run was stopped ends after `resume`, with a review or comment that says so. A new release starts it again.

## The findings file

Only a patch leaves a box. So the reviewer writes one file, `.factory/findings.json`, and the controller discards the rest of the patch:

```json
{
  "schemaVersion": 1,
  "findings": [
    {
      "file": "src/price.py",
      "line": 12,
      "problem": "The price can be negative.",
      "consequence": "A customer gets money for buying.",
      "mustFix": true
    }
  ]
}
```

Its schema is [`findings.schema.json`](../packages/factory/src/factory/schemas/findings.schema.json); the task holds it too. The texts are shown in code blocks, so that no link, mention or image comes out of them. A file that is already in the pull request does not count.

## The reproduction file

A worker that is to reproduce a bug writes `.factory/reproduction.json`, also when it could not. It is no part of the proof, and the controller leaves it out of the test that it shows:

```json
{
  "schemaVersion": 1,
  "test": "test_price_is_two",
  "tried": "Called price() with an empty basket and got 1.",
  "question": "Which price did you expect for an empty basket?"
}
```

`test` is the name of the new test as the test run prints it, or `null` when there is none. The question is asked only when there is no test or the test passes. The schema is [`reproduction.schema.json`](../packages/factory/src/factory/schemas/reproduction.schema.json).

A repository whose `.gitignore` hides `.factory/` cannot be worked on.

## The specification file

A worker that is to write the tests for a feature writes `.factory/specification.json`:

```json
{
  "schemaVersion": 1,
  "criteria": [
    {
      "criterion": 1,
      "tests": [{ "name": "test_list_sold_shows_only_what_is_sold", "failsNow": true }],
      "question": null
    },
    {
      "criterion": 2,
      "tests": [{ "name": "test_list_stays_without_the_option", "failsNow": false }],
      "question": null
    }
  ],
  "changedTests": [{ "file": "tests/test_list.py", "criterion": 1 }],
  "summary": "The tests call the command. It knows the option now and ignores it."
}
```

There is one entry for each criterion that is not by hand, with tests or with a question. `changedTests` names each file with tests that was there and of which a line is changed or removed, with the criterion that asks for it, and is empty when there is none. What the file says is compared with the checks and the patch. The schema is [`specification.schema.json`](../packages/factory/src/factory/schemas/specification.schema.json).

## The fix file

A worker that is to fix a bug writes `.factory/fix.json`, also when it could not:

```json
{
  "schemaVersion": 1,
  "explanation": "The price of an empty basket came from the last customer's. It now starts at 0."
}
```

It is for the people who read the draft, and no part of the proof: without it a fix counts all the same. The schema is [`fix.schema.json`](../packages/factory/src/factory/schemas/fix.schema.json).

## The build file

A worker that is to build a feature writes `.factory/build.json`, also when it could not. It has the same form and the same weight as the [fix file](#the-fix-file). The schema is [`build.schema.json`](../packages/factory/src/factory/schemas/build.schema.json).

## Running it

You need:

- **A factory directory** whose worker names an agent definition that your AMP has (`x-amp.agent`).
- **AMP** in full mode on the same machine, [reachable](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#reaching-it) on its loopback address.
- **A GitHub App** ([how to create it](github-app.md), [ADR-0004](adr/0004-github-app-and-its-key.md)), installed in the target repositories, with the rights `Contents: read`, or `Contents: write` for a factory that fixes bugs or builds features, and `Pull requests: write`, `Issues: read` for the issues that a pull request closes, and `Issues: write` for a factory that works on issues and for creating labels. The controller asks for tokens with only what each use needs, for one repository, also when the App has more.
- **The App's private key** as a file that only you can read.
- **A directory for its state** that only this controller uses.

```sh
docker build --file packages/factory/Dockerfile --tag factory \
  --build-arg COMMIT="$(git rev-parse HEAD)$([ -z "$(git status --porcelain)" ] || echo -dirty)" .
mkdir -p -m 700 "$HOME/.local/state/factory"
docker run --rm --name factory --network host \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  --volume "$HOME/.config/agent-microbox-factory/app.pem:/run/factory/app-key.pem:ro" \
  --volume "$HOME/.local/state/factory:/var/lib/factory" \
  --volume "<factory directory>:/run/factory/directory:ro" \
  factory run /run/factory/directory --app-id <id> --key-file /run/factory/app-key.pem
```

- `COMMIT`: what the controller says about [its version](#which-version-did-it). Without it the commit is unknown.
- `--network host`: AMP listens on the loopback address of the machine.
- `--user`: your own user, who can read the key file and write the state.
- Several factories: mount each directory and name them one after the other.
- For safe mode: mount the folder that also holds the version file ([versions.md](versions.md#safe-mode-and-free-mode)).
- For the page: one more folder and one more option ([page.md](page.md)).
- `docker stop factory` ends it. A run that is going on goes on in AMP, and the next start picks it up.

| Option | Default | |
|---|---|---|
| `--app-id` | required | The App's id, from its settings. |
| `--key-file` | required | The App's private key. It is read once, at the start. |
| `--amp-url` | `http://127.0.0.1:8080` | |
| `--github-api-url`, `--github-url` | GitHub's | For the tests, and for a GitHub of your own. |
| `--safe-mode`, `--free-mode` | neither | Whether each factory has to match its [version file](versions.md#safe-mode-and-free-mode). Without either nothing is checked, and the start says so. |
| `--interface` | none | The socket to make for [the page](page.md). Without it there is no page. |
| `--prometheus-url` | none | AMP's Prometheus, for [the state of AMP](page.md#the-state-of-amp) on the page. |
| `--grafana-url`, `--langfuse-url` | with `--prometheus-url`: `http://localhost:3001`, `http://localhost:3000`; else none | Where the page's links to them lead. The controller asks neither. |
| `--poll-seconds` | 60 | The time between two looks. |
| `--state-dir` | `/var/lib/factory` | See [Restart and stop](#restart-and-stop). |
| `--max-…` | | See [Limits](#limits). |
| `--allow-mock-model` | off | Work also while AMP answers with the mock model. |

### Creating the labels

This creates the labels in every target repository of a factory that are missing there: those of its triggers and, for a factory that works on issues, `in-progress`, `needs-info` and `ready-for-human`. It changes no label that is there. The App needs `Issues: write` for it.

```sh
docker run --rm --user "$(id -u):$(id -g)" \
  --volume "$HOME/.config/agent-microbox-factory/app.pem:/run/factory/app-key.pem:ro" \
  --volume "<factory directory>:/run/factory/directory:ro" \
  factory labels /run/factory/directory --app-id <id> --key-file /run/factory/app-key.pem
```

### When it does not start

An address that is not on this machine must begin with `https://`. The controller logs what it does to standard error. A directory that `factory check` accepts can still be refused, with the part that the controller [cannot carry out yet](factory-format.md#what-the-controller-carries-out-so-far). In safe mode a factory without a matching version file is refused, and with it all others of that start.

## The key and the tokens

- No box gets a credential: neither the task nor the bundle holds one, and AMP is never told of them.
- The key is no option and no environment variable, only the path of its file is. The build of the image lets in no file but the program's own (`packages/factory/Dockerfile.dockerignore`).
- git gets a token that can only read the files of this repository, in the environment of its one process. It lives an hour at most.
- Redirects are not followed, so a token goes to no other address.

Tests look for the key, its signatures and the tokens in everything that leaves the controller (`packages/factory/tests/test_controller.py`, `t2_container.py`).
