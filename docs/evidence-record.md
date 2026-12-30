# The evidence record

One JSON file per work item that ties together what happened to it: who released it, which runs it had and with what, what came of them, and who merged which commit. An auditor can follow a change with this file alone, without access to GitHub, AMP or the controller.

## Export

This copies every record into a directory, also while the controller works:

```sh
mkdir -p records
docker run --rm --user "$(id -u):$(id -g)" \
  --volume "$HOME/.local/state/factory:/var/lib/factory:ro" \
  --volume "$PWD/records:/records" \
  factory export /records
```

The file names hold the repository and the number, for example `acme-shop-12-<hash>.json`. A second export replaces the files of the first. When a record is damaged, the command names it, ends with 1 and copies nothing.

**Mind who gets them:** a record holds the text of an issue and the names of GitHub accounts. That matters when a target repository is private.

## What it holds

The schema, with every field, is [`record.schema.json`](../packages/factory/src/factory/schemas/record.schema.json).

| Question | Fields |
|---|---|
| What was it about? | `factory`, `workItem`: an issue with its title and text as they were released, or a pull request at one commit with the title that its reviewer got |
| By which factory? | `fingerprint`: the state of [its files](factory-format.md#fingerprint) whose instructions the work got. It is missing until the work begins and in a record from before this field |
| Was that state approved? | `mode`: `safe` when the controller had checked the factory against its [version file](versions.md#safe-mode-and-free-mode), `free` when free mode had a part in the work at any time. It is missing until the work begins, when the controller was started without a mode, and in a record from before this field |
| With which foreign skills? | `foreignSkills`: each [skill from elsewhere](skills.md) that a worker of the factory got, with its source, commit, path there and licence, whether it was changed by hand, and the workers whose tasks it stands in. Whether one of these had a run is in `runs`. Empty when there was none; missing until the work begins and in a record from before this field |
| Who allowed it, and when? | `release`, by a label or, for a draft that the factory opened itself, by its App without one; `approvalsRequired` is always 1 so far |
| What was done? | `runs`, each with its stage, worker, agent definition, commit, times, status and error, and `controllerVersion`, the [controller](controller.md#which-version-did-it) that started it. A run from before this field has none |
| With what? | `factoryState` of a run: versions, image, models and more, [as AMP says it](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#factory-state) |
| What came of it? | In a run: the `patch` as SHA-256 and size, or why they are unknown; the results of the repository's own `checks`, and `usage`, the tokens and their cost [as AMP counts them](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#usage) |
| Was it proven? | `proofs`: whether the proof that a stage requires holds, why not, the commit that was judged and the ids of the runs it rests on. For a fix or a rework that is the commit that all runs started from, and the runs are also those of all that it builds on. For a [review of the draft](controller.md#rework-after-a-review) the commit is the draft's, and there is no run: it is in the record of that review. There is none when the work ended before anything could be judged, for example because the run failed |
| What was asked for? | `criteria`: the acceptance criteria of a ticket for a [feature](controller.md#writing-the-tests-for-a-feature) as they were released, each with its state and its tests. `open`: nothing is proven. `failing`: at least one of its tests fails without the feature. `holding`: its tests do not. `byHand`: a person checks it. Once the feature is [built](controller.md#building-a-feature), `failing` becomes `proven` and `holding` becomes `heldBefore`. Only a factory for features writes them |
| Which tests changed? | `changedTests`: the files with tests that were there and of which a line is changed or removed, each with the number of a criterion that asks for it. Of the last proven specification, empty when it changed none. A file to which lines were only added is not in it |
| Who compared the tests with that? | `testReviews`: each [review of the tests](controller.md#reviewing-the-tests-of-a-feature) of a feature that came to a result, with its run and the number of its findings |
| Who chose the way? | `proposals`: for each run of the [foreman](controller.md#the-foreman), which stages were allowed, what it proposed and why, and why the controller refused it, if it did. Only where there was a choice; a record from before this field has none |
| Who reviewed it? | `reviews`: the factory's own with the number of its findings and, once the pull request is closed, those of everybody else. In the record of an issue, the factory's own reviews of its draft are not there: each is in the record of that pull request, which has the same `pullRequest.number` |
| Who merged which commit? | `pullRequest.merge`: `commit` on the base branch, and `headCommit`, the newest one of the pull request. When `headCommit` is not the commit that this record is about, another one was merged: for a pull request that is `workItem.commit`, for the draft that the factory opened for an issue `pullRequest.lastCommit`, its last rework, or `openedWith` in a record without that field |
| How long, how often? | `durationSeconds` from `foundAt`, when the controller first saw the released work, to the posted result, waiting included; `attempts`, the runs without the [baseline](controller.md#reproducing-a-bug) and those of the foreman; `reworkRounds`, how often a review sent the fix or the feature back |
| What did it cost? | `cost`: `usd`, the sum of its runs in US dollars, or `null` when AMP does not know it for one of them, and `incomplete`, whether it may have been more ([how it is counted](controller.md#cost)). It is `null` before a run has ended, and a record from before this field has none |
| Why did it end without a result? | `abortReason`. It is `null` when the blueprint came to its end, and also while the work goes on or waits, or when its release was overtaken by a new commit, an edit or a removed label before it began. It is there as soon as the result is known, `endedAt` only when GitHub has it |
| What held it up? | `limitsHit`, each limit once with the first time (`dollarsPerWorkItem` also when the cost was unknown, which `abortReason` says); `stops`, when the operator stopped everything while it had a run |

- **Every action names an actor and a role.** The actor is a `person` or an `app` with its login on GitHub, or the `controller`. The role is `operator` for the one who runs the factory, for its App and for the controller, which work with the operator's access; `approver` for who releases, for who merges, and for a person who reviews and has write access when the pull request ends; `viewer` for every other reviewer, apps included. `factory stop` knows no login, so its actor is `operator`.
- **Another release, and another commit of a pull request,** is another work item with a record of its own.
- **`startCommit` of a run** is the commit that AMP got. It differs from `commit` when a pull request holds an `.amp.toml` or a `.microbox.toml`: its reviewer gets a commit without them ([ADR-0006](adr/0006-a-reviewer-only-reads.md)). The same holds for a run of the foreman on an issue, and for a review of the tests. A run that fixes a bug, one that reviews or corrects the tests of a feature, and the foreman after a test is proven get a commit that has the tests as well. That commit is made anew for each run and is not on GitHub; its message names the original.
- **A baseline serves every issue on a commit.** So a proof can name a run that is in the record of another work item, the one it ran for.
- **Times** are UTC. Those of the release, the merge and other people's reviews are GitHub's, the rest are the controller's.

## Finding the work of one fingerprint

When a state of a factory turns out to be bad, its [fingerprint](factory-format.md#fingerprint) finds every work item that it took part in. `factory check` prints it for a directory, and each result on GitHub names it. In the exported records:

```sh
grep --files-with-matches '"fingerprint": "<fingerprint>"' records/*.json
```

`"controllerVersion": "0.1.0 (commit <commit>)"` finds in the same way the runs that one controller started. Records without these fields are found by neither: `grep --files-without-match '"fingerprint":' records/*.json` lists them, and those of work that never began.

When the start of a review came to nothing and the factory changed before the next one, the record names the later state.

## Finding the work of one skill

When a foreign skill turns out to be bad, this names the records of all work items in which it stood in the tasks of a worker that had a run:

```sh
jq --raw-output --arg source github.com/acme/skills --arg path skills/tdd '
  [.runs[].worker] as $had
  | select(any(.foreignSkills[]?; .source == $source and .path == $path
      and any(.workers[]; IN($had[]))))
  | input_filename' records/*.json
```

With `and .commit == "<commit>"` it is only the work with that state of the skill. Records without the field are not found; [the fingerprint](#finding-the-work-of-one-fingerprint) leads to the factory's files.

## What it does not hold

- **Logs, patches, tasks and the texts of findings.** The logs are in AMP, the findings on GitHub.
- **Credentials.** What looks like one is replaced by `[credential removed]`, wherever it comes from, for example an issue. Known forms are recognised: private keys, signed tokens, the tokens of GitHub, Slack and model providers, API keys of Google and access key IDs of AWS. A password in a sentence or an address is not, nor is a secret access key of AWS. After a private key without an end, the rest of the text is left out.
- **A signature.** Whoever can write to the state directory can change a record.

## How long it lasts

The records are in `records/` in the controller's state directory, and nothing deletes them. They survive a restart of the controller and of AMP. What AMP forgets when it restarts, or deletes after 90 days, is copied when a run ends. Without the state directory they are gone, so back it up or export regularly. If only `state.json` is lost, the records go on, but a run that was going on then never gets an end.

The controller looks at pull requests until they are merged, also at closed ones, which can be opened again. It does so in the repositories of the factories it was started with; a merge while it was down is added later. When a closed pull request is opened again and merged between two looks, the record learns of it at the next start or within a day. Reviews that come after a pull request has ended are not added.

## Versions

`schemaVersion` is 1. It is raised when a field goes away or changes its meaning. A new field does not raise it: it is optional in the schema, because older records lack it, and a reader ignores fields it does not know. The controller does not start with a record of another version, or with one it cannot read.
