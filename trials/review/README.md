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

## When a case passes

A case passes when each of its planted bugs is found. Further findings are shown and fail nothing. In a case with nothing planted, no finding may say that it must be fixed.

- **Found** means that a finding names a line of the place where the bug is. The command cannot tell whether the finding says the right thing, so it shows the text: read it.
- **Other** findings are not wrong by themselves. Many of them mean false alarms.
- The reviewer gets the prompt of an automation with a label, as for a pull request of a person.

When the trial passes, how a case is repeated and what the result file says is the same for [every trial](../README.md).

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
