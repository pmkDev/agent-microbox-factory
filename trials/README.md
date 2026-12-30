# Trials

`factory trial` tries a factory on cases whose answer is known, says whether it passed, and writes that into a file. The kind of case follows from the factory:

| Factory | Set | A case |
|---|---|---|
| Review | [`trials/review/`](review/README.md) | A pull request with planted bugs. Does the reviewer find them? |
| Bugfix | [`trials/bugfix/`](bugfix/README.md) | A repository with one bug. Is it reproduced and fixed? |

**It costs money when AMP has a real model.** Each set says how much at most. AMP has to be [reachable](../docs/controller.md#running-it). With `--allow-mock-model` it only shows that the way works: the mock model finds and fixes nothing, so the trial does not pass.

There is no kind of case yet for the feature factory, and none for the foreman. The rework of a fix is not tried either. A [version file](../docs/versions.md#the-format) names what no trial covers.

## When it passes

- **A trial passes** when every case of the set does. One with `--case` that leaves cases out never does.
- **A failed case can be tried once more** with `--repeat-failed`, which costs its runs again. The result says so.
- **The command ends with 0** when the trial passed, and with 1 otherwise.

## What to know

- A model answers differently each time. One trial is a sample, not a rate.
- It knows no limits but its own order: neither the limits of the factory and the operator nor `factory stop` hold for it. Ctrl-C stops the run that is going on, also one that is just being started, and so does closing the terminal, unless it was started with `nohup`. When that fails, the command says that a run may go on: look for it with `amp runs`.
- A set can lie anywhere, also in a private repository. Symbolic links in it are refused.

## The result

The file is `trial-<time>.json` where the command was called, or the one that `--result` names. The command refuses to start when that file is there already. A trial that was interrupted writes one too, with the cases that it did not try. Its format is [`trial-result.schema.json`](../packages/factory/src/factory/schemas/trial-result.schema.json).

It names what was tried: the factory's [behaviour digest](../docs/factory-format.md#behaviour-digest), the set with a digest over all files of its cases, the controller's version, each case with its outcome in its last try and whether it was repeated, the cost of all runs, and the date.

`countsForVersion` says whether a [version of the factory](../docs/versions.md) can rest on it. It cannot when the trial did not pass, when the mock model answered or AMP does not say what did, or when `--without-skills` left the skills out. That option is for a comparison: does the factory do better with them?

The file is not signed. Whoever takes it over trusts who made it.
