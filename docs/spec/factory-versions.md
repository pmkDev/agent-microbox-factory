# Spec: Factory versions and skills

Status: approved (maintainer, 2026-12-30)
Date: 2026-12-30

The design comes from the grilling session of 2026-12-30 with the maintainer. What was decided while writing is under [Decided after the session](#decided-after-the-session).

This spec builds on the one for the [review factory and bugfix factory](review-and-bugfix-factory.md) and on the [feature factory](feature-factory.md). What they say about the boundary to AMP, the foreman, the GitHub App, evidence, the page and operation holds here too and is not repeated. Terms are those of [GLOSSARY.md](../../GLOSSARY.md); new ones are under [Terms](#terms).

## Problem Statement

The prompts and skills of a factory decide how its agents work. But I cannot say which ones produced a pull request, and I cannot hold a factory at a version that I know to be good:

- The evidence record gives the factory's name and nothing about its content, nor which controller carried it out. When a prompt turns out to be bad, I cannot find the pull requests that it shaped.
- The controller starts with whatever is in the directory. Nobody notices an unintended change.
- Good skills exist already, in public repositories and in a team's own marketplace. I can only copy them by hand, and nothing remembers where a copy came from.
- A skill with further files or scripts is refused, although the standard for skills has them.
- Whether a changed prompt makes the agents better or worse shows only in real work. There is a trial set for the reviewer, but nobody has to run it, and there is none for the workers that write tests and fixes.

A small team that wants to use a factory needs all of this before it can trust one.

## Solution

Every factory has a fingerprint over all its files. It stands in each evidence record, pull request and review, with the version of the controller.

The controller has two modes. **Safe mode is the default:** it starts only a factory that matches its version file. That file names the fingerprint, where each foreign skill came from, and a passed trial. Merging it on GitHub approves the version. **Free mode** takes any source and any state, has to be switched on at each start, and says so wherever a person reads a result.

Foreign skills come with their further files. [APM](https://github.com/microsoft/apm), a package manager for skills, fetches them outside of the controller and the box, and the files are committed like any other.

```mermaid
flowchart LR
  S["Git or marketplace"] -->|APM, exact commit| D[Factory directory]
  D --> T[Trial]
  D --> V["Version file:<br/>fingerprint, sources, trial"]
  T --> V
  V --> P[Pull request]
  P -->|merge approves| C{Controller in safe mode}
  C -->|everything matches| R[Works]
  C -->|anything differs| X[Does not start, says why]
```

The first set of skills is a selection of [Matt Pocock's](https://github.com/mattpocock/skills), with which the maintainer works already.

## User Stories

### Knowing which version did it

1. As a maintainer, I want each pull request and review of a factory to name the factory's fingerprint and the controller's version, so that I know what produced it.
2. As an auditor, I want the evidence record to hold both, and the foreign skills with their sources, so that I can follow a result back to the text that shaped it.
3. As an auditor, I want to find every work item that a certain version or skill took part in, so that I can look at them again when it turns out to be bad.
4. As an operator, I want one command to show a factory's fingerprint, so that I can compare two machines.
5. As a maintainer, I want the fingerprint to change with any file of the factory and with nothing else, so that the same fingerprint always means the same factory.
6. As an auditor, I want a record from before this feature to stay valid, so that old evidence is not lost.

### Safe mode

7. As an operator, I want safe mode without setting anything, so that nobody runs an unchecked factory by accident.
8. As an operator, I want the controller to refuse a factory whose files differ from its version file, so that no change slips in.
9. As an operator, I want it to refuse a version whose prompts, skills or models have no passed trial, so that no untried change of behaviour works on my repositories.
10. As an operator, I want the refusal to say what differs and what to do, so that I am not stuck.
11. As a maintainer, I want merging the version file to be the approval, so that my rules on GitHub decide who may approve and how many people it takes.
12. As a maintainer, I want a list of allowed sources of skills in the repository, so that a new source is a decision of its own.
13. As a maintainer, I want to change a limit or a protected path without a new trial, so that only a change of behaviour costs money.

### Free mode

14. As someone trying out the factory, I want to start it with any skill and any state of a source, so that I can experiment without ceremony.
15. As an operator, I want to switch free mode on at each start and never in a factory's files, so that a pull request cannot take the protection away.
16. As a reader of a pull request or a review, I want to be told that it comes from free mode, so that I read it with more care.
17. As an operator, I want the warning at the start and on the page too, so that I do not forget how the controller runs.
18. As an auditor, I want free mode to record fingerprints as well, so that even an experiment can be followed.

### Updating and going back

19. As a maintainer, I want to update one skill to a chosen version and see the changed text in a pull request, so that I read what will instruct my agents.
20. As a maintainer, I want to see from where and from which commit a skill came, so that I can check the original.
21. As a maintainer, I want to be told when a foreign skill was changed by hand, so that "unchanged" is a fact.
22. As an operator, I want to go back by starting the previous version, so that a bad update is over in minutes.
23. As a maintainer, I want an issue that is in work to keep the instructions it began with, so that an update does not mix two versions in one result.

### Skills from elsewhere

24. As a maintainer, I want skills from git repositories and Claude Code marketplaces, so that I can use what exists.
25. As a member of a small team, I want skills from our private marketplace, so that the factory works the way we do.
26. As a security reviewer, I want neither the controller nor a box to get the credentials for a private source, so that no agent can reach it.
27. As a security reviewer, I want only skills to be taken from a plugin, never its hooks, MCP servers or other programs, so that a plugin cannot change how a box is run.
28. As a maintainer, I want to be told what was left out of a plugin, so that I am not surprised when something is missing.
29. As a maintainer, I want the factory to go on when a source or APM disappears, so that I depend on neither.
30. As the author of a skill, I want my licence to travel with it, so that its terms are kept.

### Skills with further files

31. As a maintainer, I want the further files and scripts of a skill to reach the agent, so that skills work as their authors wrote them.
32. As a maintainer, I want these files to stay out of the patch, so that no skill ends up in a pull request.
33. As a maintainer, I want a clear refusal when a worker's skills are too large for a task, so that nothing is cut off silently.
34. As a maintainer, I want a clear refusal of a skill with fields that the format does not have, so that no part of it is ignored silently.
35. As a security reviewer, I want a reviewer to be able to read a skill's scripts but not to start them, so that a reviewer still only reads.

### The first set

36. As a maintainer, I want proven skills for writing tests, finding bugs and designing code to come with the factory, so that a new user starts with something that works.
37. As a maintainer, I want to take them unchanged, so that an update stays easy.
38. As a maintainer, I want the workers to know that nobody answers questions and that the factory's rules come first, so that a skill written for a conversation does not stop a run.
39. As a maintainer, I want the reviewer and the workers whose work it reads to share no foreign skill, so that one bad text cannot mislead both.
40. As a maintainer, I want the reviewer to keep a new skill only if it reviews at least as well with it, so that fashion does not decide.
41. As a maintainer, I want to go on planning with `/to-spec` and `/to-tickets` outside of the factory and hand it the finished issues, so that the decisions stay with me.

### Trials

42. As a maintainer, I want planted bugs for the workers that write tests and fixes too, so that a change of their skills is measured.
43. As a maintainer, I want to run the same cases with and without skills, so that I see whether they help.
44. As a maintainer, I want a trial to pass only when all its cases pass, so that "passed" needs no interpretation.
45. As a maintainer, I want to repeat a failed case once and see that it was repeated, so that one unlucky answer does not cost a whole trial.
46. As a maintainer, I want to know what a trial cost, so that I can plan with it.
47. As a member of a team, I want to use our own cases, so that the trial resembles our code.
48. As an operator, I want to be told which stages of a factory no trial covers, so that I do not take them for tried.

## Implementation Decisions

### Terms

- **Fingerprint:** SHA-256 over all files of a factory directory: their paths, their contents and whether they can be executed.
- **Version file:** a file next to a factory directory, not in it. It says what an approved version of the factory consists of.
- **Safe mode** and **free mode:** whether the controller insists on a version file. Not the safe mode of Claude Code, in which every worker runs in both.
- **Foreign skill:** a skill that was taken from a source outside the repository. The others are its own.
- **Source:** a git repository or a marketplace that skills come from.
- "Release" stays the label on an issue or pull request. An approved state of a factory is a *version*.

### Fingerprint and controller version

- `factory check` prints the fingerprint. It depends on nothing outside the directory: not on its place, times, owner or git.
- The controller's version is that of its package and the commit it was built from. The commit is given when the image is built. When it is missing the version says so, and is never guessed.
- The evidence record gets, as optional fields, the fingerprint, the mode and the foreign skills with source and commit for the work item, and the controller's version for each run, because a controller can be replaced while work goes on. Its version stays 1.
- The draft of a pull request, the comment for each rework and each review name fingerprint and controller version in one line.
- The page and the controller's interface show both for each factory.

This is the first ticket. It needs nothing of the rest and has to be there before the [acceptance of the feature factory](feature-factory.md#acceptance), because it cannot be added to old results.

### The version file

One command writes it from the directory, and a person commits it. It holds:

| Part | Content |
|---|---|
| Fingerprint | of the directory |
| Foreign skills | for each: its place in the factory, source, exact commit, path there, licence |
| Behaviour | a second digest, over what the agents get: the prompts of workers, stages and automations, all skills, models and agent definitions |
| Trials | for each: the set with its digest, the behaviour it was run with, the controller's version, each case with its result and whether it was repeated, the cost, the date |

- **It lies next to the directory,** because a fingerprint cannot contain itself and because the Open Factory Spec has no such file. The format of a factory gets nothing of it.
- **The command refuses** a foreign skill whose source is not on the list of allowed sources, and one whose files differ from what was fetched. Who changes a foreign skill makes it their own and says so.
- **The list of allowed sources** is a file of its own, so that a rule on GitHub can ask for a certain reviewer when it changes.
- **`main` may be ahead of the version file.** A version is made when somebody wants one, not with each change of a prompt. Until then safe mode refuses that state. A git tag gives a version its name for people; the controller does not look at it.

### Safe mode and free mode

| | Safe (default) | Free |
|---|---|---|
| Switched on | by nothing | by an option of `factory run`, for all its factories |
| Version file | required, and everything has to match | not looked at |
| Sources | those on the list | any |
| Version of a skill | an exact commit | also a branch or "latest", as it was fetched before the start |
| Trial | passed, for this behaviour | not needed |
| Anything differs | the controller does not start and names it | it starts |
| Warning | none | at the start, on the page, in each pull request and each review |

- **All factories named at a start have to match.** Otherwise none starts, as with a directory that `factory check` refuses.
- **The files are read once, at the start,** as today. A change on disk has no effect until the next one.
- **What always holds:** the limits of the box, the rights of the controller alone, the proofs, protected paths, limits, a reviewer that only reads, no merge, and from a plugin only skills.
- **The warning** says that the version of this factory was not approved or tried, that a skill can hold hidden instructions, and that the result needs a careful reader.
- **Going back** is starting the previous version: check out its state, start again. An issue in work keeps its instructions, as today. A controller that is older than its state may refuse to start; the guide says so, and that going back begins with the factory and not with the controller.

### Fetching skills

- **APM fetches, a command of ours takes over.** APM resolves a source to a commit and keeps it with a hash of each file in its lock file. Our command copies the chosen skills from there into the factory, for all workers or for one, with their licence, and lists what else the plugin had.
- **Both run on a person's machine or in their CI, before the start.** They use that machine's own access to private sources. The controller's image does not contain APM, and the controller never fetches a skill.
- **`skill-sources.yaml` in the factory** keeps source, commit, path, licence and a digest for each foreign skill ([guide](../skills.md)). It is written before there is a version, so it cannot wait for the version file, which takes these facts from it.
- **The files are committed.** So the start needs no source, and a review shows the text.
- **In free mode the guide fetches first and starts then.** "Latest" is what was fetched; it does not change until the next start.
- **APM has to prove itself first.** A trial with a private test marketplace shows that it fetches one skill from it, holds it at a commit, repeats that commit after the source has moved on, and leaves hooks and MCP servers out of what we take. If it does not, the maintainer decides anew; the rest of this spec does not depend on it.
- **Imports as the Open Factory Spec has them stay refused.** It allows that, as long as they are refused with an error.

### Skills with further files

- A skill may hold any regular files next to its `SKILL.md`. Symbolic links stay refused.
- **AMP needs no change.** A task is a shell command. The controller begins it with the further files in packed form and unpacks them into a directory outside of the workspace, before the agent starts. So they are in no patch and in no check.
- The text of `SKILL.md` stands in the task as today, now with the directory where its files are. The agent opens them when it needs them.
- **The limit of 64 KiB for a task holds for all together.** `factory check` counts the packed files and refuses a factory that cannot fit.
- The files belong to the instructions that an issue in work keeps.
- They are there for every worker. A reviewer and the foreman have no tool that starts a program, so for them a script is a text.
- **Fields in `SKILL.md` stay as strict as now:** `name`, `description`, `license`, `metadata`. A skill with another one, for example `disable-model-invocation`, is refused with the field's name.

### The first set

Version 1.3.2 of Matt Pocock's skills, under the MIT licence, unchanged:

| Skill | For | Why |
|---|---|---|
| `tdd` | workers that write tests, fixes and features | what a good test is, and what to avoid |
| `diagnosing-bugs` | the worker that reproduces and fixes bugs | first a signal that shows the bug, then a cause |
| `codebase-design` | workers that write code | words and rules for where code belongs |
| `code-review` | the reviewer, on trial | its list of things to look for |

- **Not in a box:** `to-spec`, `to-tickets` and `triage`, which talk to a person and write to the issue tracker, and `implement`, which only calls two of the others. All four have a field that the format refuses. `/to-tickets` already writes the list of [acceptance criteria](feature-factory.md#the-criteria) that the feature factory reads.
- **These skills are written for a conversation.** `tdd` wants to agree on what to test, `diagnosing-bugs` shows its hypotheses, `code-review` starts two more agents and uses git, which the reviewer cannot. So the controller puts a fixed text before all skills: nobody answers, a question belongs into the worker's answer file, other skills cannot be called, and the factory's instructions come before those of a skill.
- **`code-review` stays only if** the reviewer finds at least as many planted bugs with it as without, and raises no more false alarms on the case where nothing is planted.
- **The reviewer shares no foreign skill** with the workers whose work it reads. Within one factory the command that writes the version file refuses it. Between two factories, such as the bugfix and the review factory, it is a rule for their author, and the guide says so.

### Trials

- **A new kind of case, for the bugfix factory:** a small repository with one bug, its checks, and the issue that reports it. It goes through reproduction and fix, with one run each and without the foreman. The controller's own proof decides, the same code as in real work.
- **Each such case has a held-out test** that no worker sees. After the fix, a run without a model checks that it passes. So a fix that satisfies only its own test does not count.
- **There are three of them at first,** next to the nine of the review factory.
- **A review case passes** when each planted bug is found. The case where nothing is planted passes when no finding must be fixed. Further findings are shown and fail nothing.
- **A trial passes** when all cases of the set pass. A failed case may be repeated once, and the result says so.
- **`factory trial` writes a result** that the version file takes in, prints the cost, and can leave the skills out for comparison. A result without the skills never counts for a version.
- **It is needed again** when the behaviour digest changes: prompts, skills, models or agent definitions. Not when limits, paths or repositories change.
- **What has no kind of case is named and not hidden.** The stages of the feature factory and the foreman have none. The version file lists them as not tried, and the controller says so at the start, but it starts.

### Documents

A new ADR for versions and the two modes. ADR-0001 stays; that a skill is one file was not part of it. The glossary, the format, the guides of the controller and the page, the record's page and the trial sets' README change with the tickets that need them. A new guide shows a small team the whole way: take a skill, try it, approve the version, update it, go back.

## Testing Decisions

A good test checks what a person on GitHub, an operator or an auditor can observe: whether the controller starts, what it says, what stands in a pull request, a record or on the page. It does not check internal calls.

### Seams

No new one. The four of the [first spec](review-and-bugfix-factory.md#seams) carry this feature:

1. **The controller between GitHub and AMP,** with a fake of each: both modes, the lines in pull requests and reviews, the warning, the record, going back. The trials run against the fake AMP, as today.
2. **The real AMP** with the scripted agent, on a runner with KVM: the further files of a skill are in the box with their contents and rights, and not in the patch.
3. **A factory directory:** its fingerprint, skills with further files, the version file and what it refuses. The command that takes over skills belongs here: it gets a directory as APM leaves it, so the tests need neither APM nor a network.
4. **The controller's read-only interface:** fingerprint, version and mode.

### Properties that need a test

- Two copies of a factory in different places have the same fingerprint. One changed byte, one renamed file and one changed executable bit each give another.
- Without an option, the controller does not start a factory that has no version file, another fingerprint, a trial of another behaviour, a failed trial, or a case missing from a trial.
- Nothing in a factory directory or a version file can switch on free mode.
- In free mode, every pull request, every review, the start and the page have the warning. In safe mode none has it.
- A changed limit needs no new trial. A changed word in a prompt, a skill or one of its files does.
- An issue that was begun before an update ends with the instructions it began with, further files included, and its record names their fingerprint.
- From a plugin with hooks, an MCP server and programs, only the skills arrive, and the rest is named.
- A foreign skill that was changed by hand is refused under its source.
- A skill's further files are in no patch, no draft and no check.
- A reviewer still has no tool that starts a program.
- A fix that passes its own test and fails the held-out one fails its case.
- A record without the new fields is still read and exported.
- No credential for a source is in the controller's image, state, log or a task.

### Acceptance

1. **The way of a skill:** one skill from a private test marketplace is fetched, fixed to a commit, updated to a newer one and set back. After each step the controller starts in safe mode, and the record names the right version.
2. **The first set at work:** all twelve cases pass, their cost is written down, and the bugfix factory, with the first set and in safe mode, turns one real bug into a reviewed pull request that is ready.

Both with real Claude, on the maintainer's machine.

## Out of Scope

- Signed evidence, signed versions and signed images of the controller. They pay off when the factory moves to a server or others use its results; on one machine the key would lie next to what it signs.
- Imports of the Open Factory Spec, and any fetching by the controller.
- Hooks, MCP servers, agents and programs of plugins, also in free mode.
- Planning and triage as stages of a factory.
- Skills with fields that the format does not have.
- Loading a skill only when it is needed. Its text always stands in the task.
- Updates proposed by a bot. Renovate may do it later.
- Trials for the feature factory's stages and for the foreman.
- Skills larger than a task allows.
- A central catalogue of skills, and measuring productivity for each version.

## Further Notes

### Order of work

1. Fingerprint and controller version in check, record, pull requests, reviews and page. Alone, and before the acceptance of the feature factory.
2. The trial of APM with a private test marketplace. Its result decides ticket 5.
3. Skills with further files.
4. Trials: the result file, the pass rule, the three bugs with held-out tests, the comparison without skills.
5. Taking over skills, with their sources and licences.
6. The version file and the two modes. Safe mode becomes the default only when the shipped factories have version files.
7. The first set, tried with and without, and the guide for a small team.
8. The acceptance run on the maintainer's machine.

### Facts to verify during implementation

- That unpacking works in a real box, for each agent definition. So far it was only tried in a local shell. Five of Matt Pocock's skills take 21 KB packed.
- That the reviewer's tool for reading reaches a directory outside of the workspace.
- That APM installs from a private marketplace without a prompt, and what it leaves on disk. It does: [the trial](../apm-trial.md).
- What a trial costs. A review in the acceptance run cost $0.45, a test and a fix together $0.20. All twelve cases would then be about $5; the limits allow up to $30, and repeated cases come on top.
- Whether the first set helps at all. If the comparison says no, the skills stay out.

### Known limits this spec accepts

- **Fixed means unchanged, not good.** A bad skill can be approved. Reading, trials and the person who merges are what stands against it.
- **The controller cannot see whether a version file was merged.** It checks that everything matches. Who can write to the operator's machine can write a matching file.
- **Trial results are not signed.** Who commits one could have made it up. The person who merges it trusts its author.
- **A trial is a sample.** All cases passed once says little about the next pull request.
- **A new controller can change the behaviour too,** because fixed parts of the tasks are in its code. The trial names the controller it was run with, but another one does not make it invalid.
- **The model behind a name can change** at its provider without any change here.
- **Until a version file is written, safe mode is in the way** of somebody who edits prompts. That is what free mode is for.

### Decided after the session

Not discussed in the grilling session, proposed with this spec and approved with it:

1. Approval is a version file next to the factory. The start command names no fingerprint.
2. Stages without a kind of trial, today those of the feature factory and the foreman, do not keep safe mode from starting. They are listed as not tried.
3. Cases for the bugfix factory have a held-out test.
4. A new controller alone needs no new trial.
5. The mode holds for all factories of one controller, not for each.
6. The list of allowed sources is checked when the version file is written, not at each start.
7. The seams above, without a new one.
