# The factory's GitHub App and the merge rule

The factory works on GitHub as a private GitHub App of its operator. It may write branches, issues and pull requests. It may not merge: GitHub refuses that by a rule on `main`, not the factory by good behaviour.

**Status:** draft. The results of the trial ([#3](https://github.com/pmkDev/agent-microbox-factory/issues/3)) are not in yet.

## Create the App

You need about ten minutes and an account that owns the target repository.

1. Open the [prefilled form](https://github.com/settings/apps/new?name=agent-microbox-factory&description=Opens%20pull%20requests%20and%20reviews%20for%20the%20factory.%20Never%20merges.&url=https%3A%2F%2Fgithub.com%2FpmkDev%2Fagent-microbox-factory&public=false&webhook_active=false&contents=write&issues=write&pull_requests=write). App names are unique on GitHub, so yours needs another one.
2. Compare the form with this table, then choose **Create GitHub App**.

   | Field | Value | Why |
   |---|---|---|
   | Contents | Read and write | push the branch with test and fix |
   | Issues | Read and write | labels and comments |
   | Pull requests | Read and write | open pull requests, post reviews |
   | Metadata | Read-only | GitHub sets it for every App |
   | every other permission | No access | above all Workflows and Administration |
   | Webhook, Active | off | the controller asks GitHub, nothing calls in |
   | Where can this App be installed? | Only on this account | the App is private |

3. Note the **App ID** at the top of the App's page. It is not a secret.
4. Choose **Generate a private key**. The browser downloads a `.pem` file. Whoever has it can act as the App.
5. Move the key out of the downloads. It never goes into a repository, an issue, a chat or an environment variable.

   ```sh
   mkdir -p -m 700 ~/.config/agent-microbox-factory
   mv <the downloaded file>.pem ~/.config/agent-microbox-factory/app.pem
   chmod 600 ~/.config/agent-microbox-factory/app.pem
   ```

6. Choose **Install App**, then **Only select repositories**, and pick the repositories the factory works on.

If the key may have leaked, delete it on the App's page under **Private keys**. It stops working at once; tokens made from it live an hour at most.

## The merge rule

[`merge-rule.json`](merge-rule.json) is a ruleset of its own with one rule, *Restrict updates*: nobody can change `main`, and a merge is such a change. Two accounts are exempt, for pull requests only:

| Exempt | ID | Covers |
|---|---|---|
| the maintainer's account | user `4198905` | the maintainer and their own Claude sessions |
| Renovate | App `2740` | Renovate's automerge |

- **Keep it separate from the other rules.** An exemption counts for a whole ruleset. In the ruleset with the required checks it would let both skip the checks.
- **Leave "Allow auto-merge" off.** GitHub's own automerge does not use exemptions, [as others report](https://github.com/orgs/community/discussions/162623). With the setting off, Renovate merges by itself, and its exemption counts.
