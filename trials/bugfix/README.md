# Trial set of the bugfix factory

Small repositories with one bug each. `factory trial` has a bugfix factory reproduce and fix them, and a test that no worker saw decides whether the bug is gone. What holds for every trial is in [trials/README.md](../README.md).

```sh
uv run --locked factory trial factories/bugfix trials/bugfix                       # all of them
uv run --locked factory trial factories/bugfix trials/bugfix --case new-year       # one
```

**It costs money when AMP has a real model:** two runs for each case, the test and the fix, each of $2 at most. That is $12 at most for the three cases, and twice that with `--repeat-failed`. The one real bug that the factory has fixed so far cost $0.20 for both ([acceptance run](../../docs/acceptance.md)). Two more runs for each case only run the checks, without a model.

```text
new-year: passed
  reproduced  test_fee_across_new_year
  fixed       every check passes, also with that test
  held out    the test that no worker saw passes too
…

bugs reproduced: 3 of 3
bugs gone: 3 of 3
cases passed: 3 of 3
cost: $…
the trial passed
```

## When a case passes

1. The repository's own checks pass before anything is changed. If not, the case has no result, and no model is asked.
2. **Reproduced:** the worker's test fails, and [the controller's proof](../../docs/controller.md) accepts it. It is the same code as in real work.
3. **Fixed:** every check passes with the fix, by the same proof.
4. **Held out:** a run without a model adds the held-out test to the worker's test and fix. Every check passes again. A fix that ends only what its own test shows fails here (`NOT GONE`).

Each worker has one run. The foreman, a second attempt and the review of the draft are not part of a trial.

## The cases

| Case | A fix that is too narrow |
|---|---|
| `miller-and-sons` | Repairs the one export that the issue names |
| `new-year` | Counts every year as 365 days |
| `weekly-mail` | Separates the one setting that the issue names |

## What a case is

```text
<case>/
├── case.yaml      # the title and the text of the issue
├── repository/    # the repository with the bug, with its AGENTS.md and the checks in .amp.toml
└── held-out/      # the test that no worker sees, at the path where it belongs
```

The format of `case.yaml` is [`trial-bug.schema.json`](../../packages/factory/src/factory/schemas/trial-bug.schema.json). The workers get the issue and `repository/`, and nothing else of the case: neither its name nor that there is a held-out test.

## Your own cases

1. Copy `new-year`. A bug that really happened, cut down to a few files, tells you most.
2. **The checks pass** on `repository/`, although the bug is there.
3. **The tests lie at the `testPaths`** of your `factory.yaml`, those of `held-out/` too.
4. **The checks fail** with the files of `held-out/` added to `repository/`. Try that in a copy, or something of the test may stay behind for the workers to see. The command does not check it: a held-out test that passes anyway proves nothing. A file that is in both folders is refused.
5. **The issue asks for all that the held-out test checks.** Otherwise a right fix fails.
6. **Nothing in `repository/` hints** at the bug or the held-out test.
