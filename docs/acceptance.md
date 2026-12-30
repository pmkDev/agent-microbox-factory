# The acceptance run

On 28 to 30 December 2026 both factories ran with real Claude, on the maintainer's machine (WSL2), against the real GitHub: first the review factory on patches with planted bugs, then both together on a real bug of the platform ([#14](https://github.com/pmkDev/agent-microbox-factory/issues/14)). Each part ran to its end once, so this is a sample and no rate.

## Result

**The review factory found all nine planted bugs** of the [trial set](../trials/review/README.md) and said nothing about the change without one. It named five further findings as must-fix; read by hand, they are justified. The table is [in the issue](https://github.com/pmkDev/agent-microbox-factory/issues/14#issuecomment-8159611756).

**The bugfix factory fixed [platform issue 187](https://github.com/pmkDev/agent-microbox-platform/issues/187),** and the review factory reviewed the fix: [pull request 231](https://github.com/pmkDev/agent-microbox-platform/pull/231). From the label to the ready pull request nobody stepped in.

| Step | Model | Time | Cost |
|---|---|---|---|
| Checks before anything was changed: all pass | none | 18 min | $0.00 |
| The test: the tests fail and name it, every other check passes | Sonnet 5.5 | 19 min | $0.12 |
| The fix: every check passes | Sonnet 5.5 | 19 min | $0.08 |
| The review: no findings | Opus 5.5 | 2 min | $0.45 |
| **From finding the label to the end** | | **61 min** | **$0.66** |

The costs are AMP's estimate from the tokens. 43 of the 61 minutes went into the platform's own checks, which ran three times.

[The page](page.md) shows both attempts, their proofs, times and costs, and the state of AMP. The picture was taken after the run:

![The page after the acceptance: one work item of each factory is done, one of the bugfix factory ended without a result](images/acceptance-page.png)

Checked by hand afterwards: the test fails without the fix and passes with it, and it fails for the reason that the issue reports. The fix changes two lines: the reported one, and a second place in the same file with the same weakness.

## What did not work

- **The first attempt ended without a pull request.** One of the platform's 2,417 tests failed by chance in the checks before the work, and the factory does not work on a commit whose checks are red. It cost nothing, because no model had been asked. The test is repaired ([platform issue 228](https://github.com/pmkDev/agent-microbox-platform/issues/228)). Any other test that fails now and then can end a work item in the same way.
- **A review often asks for a better test,** and no rework may change a test. Such a draft used to go through a rework that could not help. Now it goes to a person at once ([#58](https://github.com/pmkDev/agent-microbox-factory/issues/58)).
- **Boxes did not start when the download of their image broke off,** seen on this machine before the acceptance. AMP waits for agent-microbox 0.3.0 or later, which tries again ([platform pull request 199](https://github.com/pmkDev/agent-microbox-platform/pull/199)).

## What it does not show

- **A rework on the real GitHub.** The review found nothing, so there was nothing to rework. Only tests against a fake GitHub cover it.
- **A pull request from a fork.** See [the note in the issue](https://github.com/pmkDev/agent-microbox-factory/issues/14#issuecomment-8125611152): try it before the factory reviews pull requests of strangers.
- **What the trial set cost.** `factory trial` did not print it yet.
- **A hard bug.** This one was small, and its issue named the function.

## Doing it again

You need what [Running it](controller.md#running-it) lists, and AMP with agent-microbox 0.3.0 or later. AMP and the factory have to name the same models: since 30 December 2026 both name Opus 5.6 and Sonnet 5.6, so update them together, or the factory rejects every run. **It costs money.**

1. Switch AMP to real Claude, in the folder of the platform: `deploy/upstream.sh claude` ([its guide](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/real-claude.md)).
2. The trial set: `uv run --locked factory trial factories/review trials/review`. Each review may cost $2 at most.
3. Start [the page](page.md#starting-it), and the controller with both factories. `--max-dollars-per-work-item 5` limits each work item; the last run may exceed it.
4. Set `bug` and `ready-for-factory` on one issue of the platform. The factory comments there when it has ended, and moves the issue to `ready-for-human` or `needs-info`.
5. Export the [records](evidence-record.md), stop the controller, and switch the model off: `deploy/upstream.sh mock`.
