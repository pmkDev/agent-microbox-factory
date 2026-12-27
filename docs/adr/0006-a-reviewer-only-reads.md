# ADR-0006: A reviewer only reads

- Status: accepted (maintainer decision, 2026-12-27, ticket [#27](https://github.com/pmkDev/agent-microbox-factory/issues/27))
- Date: 2026-12-27
- Spec: [Boundary to AMP](../spec/review-and-bugfix-factory.md#boundary-to-amp)

## Context

The findings of a review are a file in the reviewer's box. Every program that runs there can write it. Two kinds of programs of the pull request's author did: install scripts of the packages that its `.amp.toml` names, which AMP installs before the agent starts, and whatever the reviewer starts itself, such as the tests. So an author could write their own review.

## Decision

- **In a review nothing runs that the author wrote.** The controller hands the commit over without `.amp.toml` and `.microbox.toml` at the root, and Claude Code gets tools to read, search and write files, but none that starts a program. So git, too, starts nothing that a pull request disguised as a git repository names in its `config`.
- **It holds for every pull request,** those of the bugfix factory included: an agent wrote them, and it may have followed a hidden instruction.
- **The agent `scripted` is exempt:** its task is a program of the factory's own, and what that starts is up to its author.

Rejected:

- The `.amp.toml` and lockfiles of the base commit: the scripts in `package.json` and the tests are still the author's.
- Letting pull requests from branches of the repository itself run their code: the bugfix factory's own come from there.

## Consequences

- The reviewer cannot try out a suspicion. Tests are the work of the repository's CI, and of the [proof](0003-proof-of-a-bug-fix.md) in the bugfix factory.
- A run in AMP that reviews such a commit names a start commit that is not on GitHub. The review names the pull request's.
- A text can still talk the reviewer into missing something. A review stays advice.
