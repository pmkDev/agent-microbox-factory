# Issue tracker: GitHub

Tickets for this repository are GitHub issues in `pmkDev/agent-microbox-factory`. Use the `gh` CLI. Where its porcelain (`gh issue …`) or GraphQL is unavailable, use REST through `gh api repos/pmkDev/agent-microbox-factory/issues…`.

- **Specs:** the file under `docs/spec/` is the source of truth. The spec issue has a short summary and a link to it, never a second copy. Tickets name the spec issue as their parent.
- **Tickets of a spec** are its sub-issues: `gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<database id>`.
- **Blockers** are GitHub's issue dependencies: `gh api --method POST repos/<owner>/<repo>/issues/<n>/dependencies/blocked_by -F issue_id=<database id>`. A ticket can start when `gh api repos/<owner>/<repo>/issues/<n> --jq .issue_dependencies_summary.blocked_by` is 0. The database id is the issue's `id`, not its number.
- **Labels:** `ready-for-agent` hands an issue to a Claude session, `ready-for-factory` to the factory ([docs/controller.md](../controller.md#release)). Do not set `ready-for-factory` or `ready-for-review` in a repository the factory works on unless the maintainer asked for it: that starts runs and costs money.
- **Publish to the issue tracker** means: create an issue. **Fetch the ticket** means: read the issue with its comments.
- Pull requests from outside are not a way to request features.
