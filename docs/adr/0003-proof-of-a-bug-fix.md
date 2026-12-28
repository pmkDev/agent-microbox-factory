# ADR-0003: A bug fix is proven by two runs, a test that fails and a fix that cannot touch it

- Status: accepted (maintainer decision, 2026-12-27)
- Date: 2026-12-27
- Spec: [Proof of a bug fix](../spec/review-and-bugfix-factory.md#proof-of-a-bug-fix)

## Context

A green check says that nothing broke. It does not say that the reported bug existed and is gone. An agent that writes test and fix together can bend one to the other, and its own word that it worked is no evidence.

AMP runs a repository's checks on a patch in a second box that the agent cannot reach, and reports each as `passed`, `failed`, `timed_out` or `error`.

## Decision

The controller finds these facts itself, from AMP's check results and the patches:

1. **Baseline:** every check of the target repository's `.amp.toml` passes on the start commit. AMP's `scripted` agent triggers them, without a model call. Otherwise the ticket ends in `ready-for-human`.
2. **Reproduced** (`x-amp.proof: reproduced`): the patch touches test paths only. At least one check is `failed`, none is `error` or `timed_out`, and the output of the failed check names the new test.
3. **Fixed** (`x-amp.proof: fixed`): the run starts from the old commit plus the test. Its patch touches no test path and no protected path, and every check has `passed`. A rework meets the same conditions.

No pull request is opened without them. The pull request has the test and the fix as two commits, so that a reader can follow the proof.

Rejected:
- One run for test and fix, with an instruction to write the test first: nothing would show that the test ever failed.
- Letting the fix change other tests than the new one: a weakened test looks like any other change.
- Asking a model whether the bug is fixed: that is the review's job, on top of the proof and not in place of it.

## Consequences

- That the test fails for the reported reason and not for another one stays a judgement. The reviewer is asked exactly that.
- "Names the new test" is read strictly ([docs/controller.md](../controller.md#reproducing-a-bug), decided with ticket [#8](https://github.com/pmkDev/agent-microbox-factory/issues/8)): the line has to mark the test as failed, as test runners do. A runner whose marks the controller does not know proves nothing until they are added. In doubt nothing is proven.
- A repository without checks in its `.amp.toml` cannot use the bugfix factory.
- Rust unit tests inside the source file they test are no test path. The reproducing test has to go into `tests/`.
- What a box cannot run (KVM, a cluster, Docker) proves nothing here. CI still runs it on the pull request.
- A fix that needs a changed test or a new dependency goes to a person. So does a review whose findings that must be fixed are all in tests, without a rework (decided with ticket [#58](https://github.com/pmkDev/agent-microbox-factory/issues/58)).
- The proof does not notice a fix that keeps the new test from running by a setting outside the test paths. A repository names such files as protected paths, and the reviewer reads the patch (noted with ticket [#10](https://github.com/pmkDev/agent-microbox-factory/issues/10)).
- A review is a fact of the same kind for the blueprint (`x-amp.proof: reviewed`, added with ticket [#11](https://github.com/pmkDev/agent-microbox-factory/issues/11)): the controller reads the findings of its own App and goes by them, and no agent says whether they are met. Whether they are right stays a judgement.
- The commits of the pull request are compared with the proven files by their tree ids, so it cannot hold anything else than what the checks saw, apart from the agents' answers in `.factory/`.
