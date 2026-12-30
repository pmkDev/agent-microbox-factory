# ADR-0008: A version is approved by merging its version file, and the operator chooses between two modes

- Status: accepted (maintainer decision, 2026-12-30, ticket [#99](https://github.com/pmkDev/agent-microbox-factory/issues/99))
- Date: 2026-12-30
- Spec: [Safe mode and free mode](../spec/factory-versions.md#safe-mode-and-free-mode)

## Context

A factory's prompts, skills and models decide what its agents do. A change of one sentence can make the results worse, and skills come from elsewhere. So it has to be clear which state somebody approved, and what it was tried with. At the same time somebody who tries out a prompt or a skill cannot pay for a trial after each change.

## Decision

- **A version is a fingerprint in a version file** next to the factory. The file also names the foreign skills with their commits and the passed trials. Merging it is the approval, so the rules on GitHub decide who may approve.
- **The behaviour digest decides about trials.** A trial counts for every state in which the agents get the same. A changed limit needs a new version file and no new trial.
- **Safe mode** starts only factories that match their version files, all of them or none.
- **Free mode** looks at no version file. It says so at the start, on the page and with each result on GitHub.
- **The mode is an option of the start** and stands in no file, so that no pull request can switch the check off.
- **A work item that free mode had a part in stays marked,** in whichever mode it ends.

Rejected:

- A version number in `factory.yaml`: it can stay the same while the files change, and the Open Factory Spec has no such field.
- The version file in the factory's directory: a fingerprint cannot contain itself.
- A mode for each factory: a reader would have to know which one holds, and the factories work on each other's drafts.
- A signature on the version file: GitHub's rules already say who may merge. It would protect from somebody who can write to the operator's machine, and they can also replace the controller.

## Consequences

- `main` can be ahead of the version file. Safe mode then refuses that state until somebody writes a new file, or goes back.
- What no trial covers, today the stages of the feature factory and the foreman, is named and not refused.
- Whoever merges a version file is trusted: it holds no proof that the trials in it took place.
- Until the shipped factories have version files, a start without an option checks nothing and says so ([#101](https://github.com/pmkDev/agent-microbox-factory/issues/101)).
