# The factory's GitHub App and the rules that bind it

The factory works on GitHub as a private GitHub App of its operator. It may write issues, pull requests and branches below `factory/`. It may not merge, write to anyone else's branch or set a tag: GitHub refuses that by rules, not the factory by good behaviour. No rule stops it from [rewriting GitHub releases](#the-rule-for-tags).

Why it is an App and how its key is kept is in [ADR-0004](adr/0004-github-app-and-its-key.md). It was tried out on GitHub on 2026-12-27: see [What was tried](#what-was-tried).

## Create the App

You need about ten minutes and an account that owns the target repository.

1. Open the [prefilled form](https://github.com/settings/apps/new?name=agent-microbox-factory&description=Opens%20pull%20requests%20and%20reviews%20for%20the%20factory.%20Never%20merges.&url=https%3A%2F%2Fgithub.com%2FpmkDev%2Fagent-microbox-factory&public=false&webhook_active=false&contents=write&issues=write&pull_requests=write). App names are unique on GitHub, so yours needs another one.
2. Compare the form with this table, then choose **Create GitHub App**.

   | Field | Value | Why |
   |---|---|---|
   | Contents | Read and write | push the branch with test and fix |
   | Issues | Read and write | labels and comments |
   | Pull requests | Read and write | open pull requests, mark them as ready, post reviews |
   | Metadata | Read-only | GitHub sets it for every App |
   | every other permission | No access | above all Workflows and Administration |
   | Webhook, Active | off | the controller asks GitHub, nothing calls in |
   | Where can this App be installed? | Only on this account | the App is private |

3. Note the **App ID** at the top of the App's page. It is not a secret.
4. Choose **Generate a private key**. The browser downloads a `.pem` file. Whoever has it can act as the App.
5. Move the key out of the downloads. It never goes into a repository, an issue, a chat or an environment variable.

   ```sh
   mkdir -p -m 700 ~/.config/agent-microbox-factory
   mv ~/Downloads/*.private-key.pem ~/.config/agent-microbox-factory/app.pem
   chmod 600 ~/.config/agent-microbox-factory/app.pem
   ```

   In WSL the downloads are in `/mnt/c/Users/<you>/Downloads`.

6. Choose **Install App**, then **Only select repositories**, and pick the repositories the factory works on. [Apply the rules](#apply-the-rules) there first. If people trust the releases of one of them, read [what no rule covers](#the-rule-for-tags) before you install.

7. For the bugfix factory, open the settings of each of these repositories, **General**, **Pull Requests**, and look at **Allow merge commits** and **Allow squash merging**. The default commit message of those you allow must not be "Pull request title and description": the description of a draft holds an agent's words, and in a commit on the default branch some of them count, such as "closes #7" or "[skip ci]".

If the key may have leaked: suspend the installation first (your account's **Settings**, **Applications**, **Installed GitHub Apps**, **Configure**, **Suspend**), because tokens made from the key live up to an hour. Then generate a new key and delete the old one; GitHub does not delete an App's only key. Lift the suspension an hour after you set it, not earlier.

## The merge rule

[`merge-rule.json`](merge-rule.json) is a ruleset of its own with one rule, *Restrict updates*: nobody can change `main`, and a merge is such a change. Two accounts are exempt, for pull requests only:

| Exempt | ID | Covers |
|---|---|---|
| the maintainer's account | user `4198905` | the maintainer and their own Claude sessions |
| Renovate | App `2740` | Renovate's automerge |

- **Keep it separate from the other rules.** An exemption counts for a whole ruleset. In the ruleset with the required checks it would let both skip the checks.
- **Leave "Allow auto-merge" off.** GitHub's own automerge does not use exemptions, [as others report](https://github.com/orgs/community/discussions/162623). With the setting off, Renovate merges by itself, and its exemption counts.
- An exempt App has to be installed in the repository, otherwise GitHub refuses the ruleset ("Actor Renovate integration must be part of the ruleset source or owner organization").

## The rule for branches

The merge rule guards `main` only. Without more, whoever has the App's key could push to a branch that Renovate or the maintainer is about to merge. [`branch-rule.json`](branch-rule.json) refuses creating, changing and deleting every branch, with these exceptions:

| Exception | Why |
|---|---|
| branches below `factory/` | the App works there, so every branch the controller makes has to start with `factory/` |
| `main` | the merge rule covers it |
| the maintainer's account | the maintainer and their own Claude sessions |
| Renovate | its own branches |

It covers all other branches instead of only `renovate/`, so a new kind of branch is guarded without anyone thinking of it. The price: any other App or account that shall push needs an entry in the list.

## The rule for tags

[`tag-rule.json`](tag-rule.json) lets only the maintainer's account create, move and delete tags. The App's right to contents includes tags, and in agent-microbox a version tag starts the workflow that publishes a new version.

**Not covered by any rule:** the same right lets the App rewrite GitHub releases, their notes included. In agent-microbox the notes hold the image digest and the command that verifies it, so a changed note could lead people to a foreign image. That the App can rewrite a release was not tried.

The maintainer accepted this risk on 2026-12-28, for as long as the key is only on their own machine, so the App may be installed in agent-microbox. Before the key moves to a server, this has to be decided again: the reasons and the alternatives are in [ADR-0004](adr/0004-github-app-and-its-key.md#decision). If you run the factory for a repository whose releases people trust, decide it for yourself before you install the App there.

## The rule for what gets into `main`

The three rules above say who may do something. [`main-rule.json`](main-rule.json) says what a pull request into this repository's `main` needs, whoever merges it, and exempts nobody:

- **Green checks:** `python`, `container`, `amp` and `zizmor`, and no new finding of CodeQL that is an error or of high severity. `15368` is the id of GitHub Actions, so nobody else can report these checks.
- **Verified signatures, squash merges only, every review thread resolved.** `main` cannot be deleted or force-pushed.

A job that is renamed in the workflows has to be renamed here too: a required check that never reports blocks every merge. The factory needs this rule nowhere. agent-microbox and agent-microbox-platform have their own, with their own checks.

Apply it once the workflow `code-scanning` is green on `main`: until then GitHub has no result of CodeQL to compare with and blocks every merge. A pull request opened before that workflow existed has to be updated from `main` first. To apply it here:

```sh
gh api -X POST repos/pmkDev/agent-microbox-factory/rulesets --input docs/main-rule.json --jq '.name + ": " + .enforcement'
```

## Apply the rules

An administrator of the repository runs this for each target repository. Change the files first where the repository differs:

- another operator: their own ID (`gh api user --jq .id`) in place of `4198905`, in all three files
- no Renovate: remove the entry `2740` from `merge-rule.json` and `branch-rule.json`
- another default branch: its name in place of `main` in `branch-rule.json`

```sh
for rule in merge-rule branch-rule tag-rule; do
  gh api -X POST repos/<owner>/<repository>/rulesets --input "docs/$rule.json" --jq '.name + ": " + .enforcement' || break
done
```

Three lines with `active` have to appear. If fewer do, a rule is missing and the App must not be installed there yet.

The maintainer applied all three to this repository, agent-microbox and agent-microbox-platform on 2026-12-27. To undo a rule, delete it in the repository's settings under **Rules**: *who may merge*, *who may write to which branch*, *who may set tags*.

## What the controller has to know

**Commits.** GitHub signs a commit the App makes through the API, but only if the request names no author or committer ([GitHub's docs](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification#signature-verification-for-bots)). With an author of its own choice the commit is unsigned. A squash merge is signed by GitHub in both cases.

**Was the issue edited after its release?** Compare the times of three things from GitHub's GraphQL interface:

| Question | Field |
|---|---|
| When was it released, and by whom? | the last `LabeledEvent` with the release label: `createdAt`, `actor` |
| Was the text edited since? | `lastEditedAt` of the issue |
| Was the title changed since? | `RenamedTitleEvent`: `createdAt` |

- The title does not count for `lastEditedAt`, so both checks are needed.
- `updatedAt` is no help: a comment changes it too.
- The REST timeline lists a new title, but not an edited text.
- Times are in whole seconds. An edit in the same second as the label has to count as an edit after it.

**Marking a draft as ready** works only through GraphQL (`markPullRequestReadyForReview`), and others report that an App's token needs `Contents: write` for it besides `Pull requests: write` ([one report](https://github.com/agentes-chat/agentes-chat/issues/1310)). The controller asks for both, and with them it works for this App ([seen on 30 December 2026](acceptance.md)). If GitHub refuses, the draft stays a draft and the issue says why.

**What right does the account have that set the label?** The App may ask `GET /repos/{owner}/{repo}/collaborators/{login}/permission`.

## What was tried

In this repository, on a branch with the merge rule and the rules that matter here from the other two repositories (signed commits, linear history, squash merges of pull requests only, one required check). GitHub's answers are in the [result](https://github.com/pmkDev/agent-microbox-factory/issues/3#issuecomment-8118213510); the Claude session merged #23 after that, and Renovate's merge was in agent-microbox.

| Tried | GitHub's answer |
|---|---|
| The App merges, check green ([#17](https://github.com/pmkDev/agent-microbox-factory/pull/17)) | refused: "Cannot update this protected ref." |
| The App pushes to the branch directly | refused, same reason |
| The App switches on automerge, with "Allow auto-merge" on for the trial, then the check goes green ([#21](https://github.com/pmkDev/agent-microbox-factory/pull/21)) | still not merged after 90 seconds, state `blocked` |
| The App changes the ruleset, or adds a workflow | refused: no right to |
| The maintainer merges ([#17](https://github.com/pmkDev/agent-microbox-factory/pull/17)) | merged |
| The maintainer's Claude session merges ([#23](https://github.com/pmkDev/agent-microbox-factory/pull/23)) | merged |
| An App on the list merges ([#21](https://github.com/pmkDev/agent-microbox-factory/pull/21), our App added for one minute) | merged |
| Renovate's automerge on agent-microbox's `main` | merged by Renovate itself, four minutes after the rule was applied there ([agent-microbox#80](https://github.com/pmkDev/agent-microbox/pull/80)) |
| A token without write access to contents merges ([#17](https://github.com/pmkDev/agent-microbox-factory/pull/17)) | refused: no right to |
| Commits by the App: contents API, Git data API, GraphQL | signed |
| Commit by the App with another author ([#20](https://github.com/pmkDev/agent-microbox-factory/pull/20)) | unsigned; the maintainer could squash-merge it |
| Issue: label, comment, new title, new text ([#22](https://github.com/pmkDev/agent-microbox-factory/issues/22)) | as described above |

Not tried: a merge by another person's account. The App stands for it: it has write access, and the rule refused it. The maintainer is the only account with access to this repository.

### The rules for branches and tags

In this repository, with the rules themselves, on branches and tags made for it. Every answer is in the [result](https://github.com/pmkDev/agent-microbox-factory/issues/25#issuecomment-8125292366), except the last three lines.

| Tried | GitHub's answer |
|---|---|
| Before the rules, the App pushes to a `renovate/` branch and sets a tag | allowed: the gap was real |
| The App pushes, force-pushes to or deletes a `renovate/` or `claude/` branch | refused |
| The App creates a branch outside `factory/`, or renames its own to a `renovate/` name | refused |
| The App sets, moves or deletes a tag | refused |
| The App creates, changes and deletes branches below `factory/` | allowed |
| The maintainer does the same with a `claude/` branch, and sets a tag | allowed |
| The maintainer's Claude session pushes with `git` | allowed |
| Renovate updates its branch ([#16](https://github.com/pmkDev/agent-microbox-factory/pull/16)) | allowed |
| Renovate merges a pull request, deletes its branch and creates a new one, in agent-microbox ([#82](https://github.com/pmkDev/agent-microbox/pull/82), then `renovate/rust-crates`) | allowed |

Not tried: a release with a new tag name, and *Update branch* or a merge into a `renovate/` branch. They should meet the same rules.
