# ADR-0004: A private GitHub App, with its key as a mounted file

- Status: accepted (maintainer decision, 2026-12-27; the risk to GitHub releases accepted on 2026-12-28)
- Date: 2026-12-27
- Spec: [GitHub](../spec/review-and-bugfix-factory.md#github)

## Context

The controller writes comments, labels, branches and pull requests, so it needs an identity on GitHub. It runs on the maintainer's machine first. AMP's [ADR-0006](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/adr/0006-no-real-credential-on-developer-machine.md) allows no real credential there, with two exceptions of its own for the model.

GitHub knows no keyless way for a program outside of GitHub Actions: an App proves itself with a private key.

## Decision

- **The identity is a private GitHub App owned by the operator,** installed only in the repositories it works on. It may write issues, pull requests and contents. It has no right to workflows or administration.
- **Its private key is a file mounted into the controller's container.** It is never an environment variable, an argument, a log line, part of an image or in this repository. The controller exchanges it for tokens that live an hour at most.
- **This is a deliberate exception to AMP's ADR-0006,** for this one key. It holds for the controller only: no box, no page and nothing in AMP gets the key or a token.
- **No inbound connection.** The controller asks GitHub every minute instead of receiving webhooks.
- **Who may merge is decided on GitHub,** by a rule on `main` of each target repository: the maintainer, whose own Claude sessions act under the same account, and Renovate. Not the App.
- **That the key can rewrite GitHub releases is accepted for now** (maintainer decision, 2026-12-28, [#45](https://github.com/pmkDev/agent-microbox-factory/issues/45)). The App's right to contents includes releases, and no ruleset covers them. In agent-microbox their notes hold the image digest and the command that verifies it, so whoever has the key could make a foreign image seem to verify (not tried). The maintainer accepts this while the key is only on their own machine: whoever steals it there can probably reach the maintainer's GitHub login too, which may do more. So the App may be installed in agent-microbox. **The decision has to be made again before the key moves to a server,** where the risk is greater.

Rejected:
- A personal access token: it acts as the maintainer, could merge as the maintainer, and lives for months.
- The maintainer's own `gh` login: the same, with all of the maintainer's repositories.
- Webhooks: they need a public address and an open port.
- For the releases of agent-microbox, a second App that may only read contents: it would remove the risk, but the factory could only review there, not fix bugs, and there would be a second key to keep.
- For the same, the digest and the command in a file on `main` instead of the notes: the release workflow would have to be rebuilt, and whoever reads only the notes could still be misled.

## Consequences

- Whoever can read the file can act as the App in its repositories until the key is revoked in the App's settings. They cannot change workflows, because the App has no right to. Where the [rules](../github-app.md) are applied, they cannot merge into `main`, write to a branch outside `factory/` or set a tag either. They can still write issues and pull requests, and rewrite GitHub releases, which is accepted for now (see the decision above).
- What the App does is told apart from the maintainer on GitHub.
- That GitHub's rule can refuse the App while allowing Renovate's automerge, and that the App's commits count as signed, had to be proven before the App gets write access to a repository that matters. It was, on 2026-12-27; what was tried and the rule itself are in [docs/github-app.md](../github-app.md).
- A test has to show that the key is in no log, comment, record, task or image.
