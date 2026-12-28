# Trial set of the review factory

Pull requests with planted bugs. `factory trial` has a review factory review them and says which bugs it found. They are folders and not pull requests on GitHub: a reviewer reads the files of its repository, and here it would find the answers.

```sh
uv run --locked factory trial factories/review trials/review                       # all of them
uv run --locked factory trial factories/review trials/review --case path-check     # one
```

**It costs money when AMP has a real model:** one run for each case, one after the other, each of $2 at most. AMP has to be [reachable](../../docs/controller.md#running-it). With `--allow-mock-model` it only shows that the way works: the mock model finds nothing.

```text
path-check
  found      The check compares paths as text without a separator. …
             shop/invoices.py:21 (must fix) `startswith` lets customer 1 read the folder of 12.
  other      shop/invoices.py:18 (optional) …

planted bugs found: 1 of 1
other findings: 1, of which must fix: 0
```

- **Found** means that a finding names a line of the place where the bug is. The command cannot tell whether the finding says the right thing, so it shows the text: read it.
- **Other** findings are not wrong by themselves. Many of them, or one for `nothing-planted`, mean false alarms.
- A model answers differently each time. One trial is a sample, not a rate.
- It knows no limits but its own order: neither the limits of the factory and the operator nor `factory stop` hold for it. Ctrl-C stops the run that is going on, also one that is just being started, and so does closing the terminal, unless it was started with `nohup`. When that fails, the command says that a run may go on: look for it with `amp runs`.
- The reviewer gets the prompt of an automation with a label, as for a pull request of a person.
- It ends with 0 when every case has a result, whatever was found, and with 1 otherwise.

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
