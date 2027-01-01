# The acceptance run

The review and the bugfix factory were accepted first. The feature factory followed and has [its own section](#the-feature-factory).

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

## The feature factory

On 30 and 31 December 2026 the feature factory ran with real Claude (Sonnet 5.6 and Opus 5.6), on the same machine, on [platform issue 234](https://github.com/pmkDev/agent-microbox-platform/issues/234): `amp runs` gets `--status` and `--json` ([#84](https://github.com/pmkDev/agent-microbox-factory/issues/84)). It took three attempts, and again this is one sample and no rate.

### Result

The third attempt ended in a ready pull request that the review factory reviewed without findings: [pull request 242](https://github.com/pmkDev/agent-microbox-platform/pull/242), merged by the maintainer. Of the six criteria four are `proven`, one `held before` and one is `by hand`.

| Step | Model | Time | Cost |
|---|---|---|---|
| Checks before anything was changed: all pass | none | 8 min | $0.00 |
| The tests | Sonnet 5.6 | 13 min | $0.43 |
| Their review: one must-fix | Opus 5.6 | 2 min | $1.08 |
| The tests, corrected | Sonnet 5.6 | 10 min | $0.18 |
| Their review: agreed | Opus 5.6 | 2 min | $1.19 |
| The feature: every check passes | Sonnet 5.6 | 11 min | $0.38 |
| **The work item of the feature factory** | | **54 min** | **$3.26** |
| The review of the pull request: no findings | Opus 5.6 | 2 min | $0.81 |

The 54 minutes include the time between the runs. All three attempts together cost $6.83. The costs are AMP's estimate from the tokens.

The script that led through the run checked, and found in order: a pull request of the App that is ready, with commits that GitHub signed; a review of its last commit that is only a comment; nothing merged by a factory; the state of each criterion; the page; the exported [records](evidence-record.md), with the factory's checksum and the controller's commit; and no key or token in the log, the state or the records.

The table of criteria was compared with the tests after the run, by two independent reviews by agents: each criterion is met, and the tests of the proven ones failed for the wrong implementations that were tried. The documentation names both options, which was the criterion left to a person.

### What did not work

- **A test that fails by chance cost a whole attempt.** In the first, every step up to and including the build was paid for; then one test of the platform that the feature does not touch failed, and the factory gave up: $2.76 and about 84 minutes, no pull request. A new release of the issue starts again from the beginning. The test is repaired ([platform issue 236](https://github.com/pmkDev/agent-microbox-platform/issues/236)).
- **A download that hung ended the second attempt.** The box of the checks did not get its toolchain within 10 minutes, so all checks ended in `error` before anything had been changed: $0 and about 13 minutes, no pull request. AMP now starts such a box again ([platform issue 239](https://github.com/pmkDev/agent-microbox-platform/issues/239)); a real download that hangs has not tried this out.
- **The issue did not say why.** The factory's comment showed `error` for every check and no reason. It was only in AMP's answer for the run's checks (issue [#115](https://github.com/pmkDev/agent-microbox-factory/issues/115)).
- **A promise outside the criteria had no test.** The agent wrote that the JSON output cannot act on the terminal. No criterion asked for it, so nothing proved it, and the review factory did not report it. A test was added by hand ([platform pull request 245](https://github.com/pmkDev/agent-microbox-platform/pull/245)).
- **It is slow.** Most of the time goes into the platform's checks, which run with each step that changes something.

### What it does not show

- **A rework after a review.** The review found nothing. Tests against a fake GitHub cover it.
- **A larger feature.** This one was small, and its criteria were written with care.
- **A criterion that needs a browser.**

To do it again, follow [the steps above](#doing-it-again) with `enhancement` instead of `bug` on a ticket that lists its acceptance criteria, and give the controller `--max-runs-per-work-item 30`.
