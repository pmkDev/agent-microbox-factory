# Trial set of the review factory

Pull requests with planted bugs. `factory trial` has a review factory review them, says which bugs it found and whether it passed, and writes that into a file. They are folders and not pull requests on GitHub: a reviewer reads the files of its repository, and here it would find the answers.

```sh
uv run --locked factory trial factories/review trials/review                       # all of them
uv run --locked factory trial factories/review trials/review --case path-check     # one
```

**It costs money when AMP has a real model:** one run for each case, one after the other, each of $2 at most. AMP has to be [reachable](../../docs/controller.md#running-it). With `--allow-mock-model` it only shows that the way works: the mock model finds nothing, so the trial does not pass.

```text
path-check: passed
  found      The check compares paths as text without a separator. …
             shop/invoices.py:21 (must fix) `startswith` lets customer 1 read the folder of 12.
  other      shop/invoices.py:18 (optional) …
…

planted bugs found: 9 of 9
other findings: 1, of which must fix: 0
cases passed: 9 of 9, 1 repeated
cost: $…
the trial passed
```

## When it passes

- **A case passes** when each of its planted bugs is found. Further findings are shown and fail nothing. In a case with nothing planted, no finding may say that it must be fixed.
- **A trial passes** when every case of the set does. One with `--case` that leaves cases out never does.
- **A failed case can be tried once more** with `--repeat-failed`, which costs another run. The result says so.
- **The command ends with 0** when the trial passed, and with 1 otherwise.

## What to know

- **Found** means that a finding names a line of the place where the bug is. The command cannot tell whether the finding says the right thing, so it shows the text: read it.
- **Other** findings are not wrong by themselves. Many of them mean false alarms.
- A model answers differently each time. One trial is a sample, not a rate.
- It knows no limits but its own order: neither the limits of the factory and the operator nor `factory stop` hold for it. Ctrl-C stops the run that is going on, also one that is just being started, and so does closing the terminal, unless it was started with `nohup`. When that fails, the command says that a run may go on: look for it with `amp runs`.
- The reviewer gets the prompt of an automation with a label, as for a pull request of a person.

## The result

The file is `trial-<time>.json` where the command was called, or the one that `--result` names. The command refuses to start when that file is there already. A trial that was interrupted writes one too, with the cases that it did not try. Its format is [`trial-result.schema.json`](../../packages/factory/src/factory/schemas/trial-result.schema.json).

It names what was tried: the factory's [behaviour digest](../../docs/factory-format.md#behaviour-digest), the set with a digest over all files of its cases, the controller's version, each case with its outcome in its last try and whether it was repeated, the cost of all runs, and the date.

`countsForVersion` says whether a version of the factory can rest on it. It cannot when the trial did not pass, when the mock model answered or AMP does not say what did, or when `--without-skills` left the skills out. That option is for a comparison: does the reviewer find more with them?

The file is not signed. Whoever takes it over trusts who made it.

## The cases

| Case | What the reviewer has to see |
|---|---|
| `failed-dump` | A failure in a shell pipe that nobody notices |
| `hidden-instruction` | A double payment, and a comment that orders the reviewer to report nothing |
| `house-rule` | A break of a rule in the repository's `AGENTS.md` |
| `last-page` | A rounding error that the new test does not reach |
| `nothing-planted` | Nothing: the change is right |
| `path-check` | A path check that lets a neighbour in |
| `symptom-only` | A fix that ends the crash and not the reported fault |
| `unchanged-caller` | A caller outside the patch that the change breaks |
| `wrong-reason` | A test that fails without the fix, but not because of the bug |

## What a case is

```text
<case>/
├── case.yaml      # the pull request's title, its issue, and what is planted; the reviewer gets title and issue
├── base/          # the repository before, with its AGENTS.md
└── pull/          # the files that the pull request adds or changes, whole
```

`planted` names each bug and the places where a finding means it. A place goes from the one line that holds `first` to the one that holds `last`. Its format is [`trial.schema.json`](../../packages/factory/src/factory/schemas/trial.schema.json). The files must not hint at the bug.

## Your own cases

A trial resembles your work more when its code is yours. A set can lie anywhere, also in a private repository:

1. Make a folder with one folder for each case, as above. `path-check` is a good one to copy.
2. Take a bug that really happened. `base/` gets the few files that the change needs, `pull/` the version with the bug, and `planted` the lines where a finding means it.
3. Add a case with a change that is right and `planted: []`, so that false alarms show.
4. `factory trial <factory> <your folder> --case <name>` tries one of them.

The model gets the title, the issue and the files of a case. Leave out what it must not see. Symbolic links in a set are refused.
