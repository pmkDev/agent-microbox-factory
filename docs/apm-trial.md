# The trial of APM

Can [APM](https://github.com/microsoft/apm), a package manager for skills, fetch skills for a factory from a private marketplace? This was tried on 30 December 2026 with APM 1.0.2 (released on 26 December), on the maintainer's machine (WSL2), against a private repository on GitHub ([#93](https://github.com/pmkDev/agent-microbox-factory/issues/93)). The [spec](spec/factory-versions.md#fetching-skills) asked for it before anything is built on APM.

**Yes, it can.** Every check of the trial held. [What to keep in mind](#what-to-keep-in-mind) is at the end.

## Repeat it

```sh
scripts/apm-trial.sh
```

It needs git, uv, and `gh` signed in to GitHub, and costs nothing. It creates the private repository `factory-skills-trial` in your account, or uses the one that is there, and pushes two versions of a small plugin to it. The plugin has two skills with further files, a hook, an MCP server and a program. Everything else happens in a new folder under `/tmp`, with a home and a cache of their own for APM; only `uv` uses its usual cache, and APM still puts two empty files into `~/.cache/apm` and `~/.apm-local`. The script says `OK` or `FAILED` for each check and ends with 1 when one failed. With `SOURCE` and `SECRET` it uses another git server ([how](../scripts/apm-trial.sh)).

## What was tried

| Question | Result |
|---|---|
| Is the marketplace private? | Yes: without a credential, git is asked to sign in, and APM cannot register it. |
| Does it fetch one skill without the other? | It sets up only this one, with its further files, its licence and the executable bit of its script. Nothing was asked. It does fetch the whole plugin, see [below](#what-it-leaves-on-disk). |
| Is it held at an exact commit? | Yes, in `apm.lock.yaml`. |
| Does another machine get the same after the source has moved on? | Yes, from `apm.yml` and `apm.lock.yaml` with `apm install --frozen`. The trial stood in for the other machine with an empty folder and an empty home and cache of APM, so it had to fetch again. |
| Does a second `apm install` change the commit? | No. `apm update` does. |
| Does the old lock file bring back the old text? | Yes. |
| Can a commit be asked for? | Yes: `<plugin>@<marketplace>#<commit>`. |

The commands that do it:

```sh
apm marketplace add <address> --name <marketplace> --ref main
apm install <plugin>@<marketplace>#<commit> --skill <skill> --target agent-skills --only apm
```

## What it leaves on disk

| What | Where |
|---|---|
| The skill | `.agents/skills/<skill>/` |
| What was asked for | `apm.yml`: the source and the names of the skills. The commit is only there when it was asked for. |
| The commit | `apm.lock.yaml`, `resolved_commit` |
| The hashes | `apm.lock.yaml`, `deployed_file_hashes`: a SHA-256 of each file of the skill |
| The licence | The plugin's `LICENSE` is copied into the skill's folder. `apm.lock.yaml` names it as `declared_license`. |
| The whole plugin | `apm_modules/<owner>/<repository>/<path>/`, with the other skill, the hook, the MCP server and the program. APM adds this folder to `.gitignore`. |
| Its own notes | `.apm-local/` |
| What it has fetched before | Outside of the folder: the cache, `~/.cache/apm`, or where `APM_CACHE_DIR` points. A later install can be served from there without asking the source. |

**The hook, the MCP server and the program are fetched and not set up.** They lie in `apm_modules/`, and APM's output names the hook and the program as left out; `apm.lock.yaml` lists the MCP server under `mcp_omissions`. For the hook and the MCP server that is due to `--target agent-skills --only apm`: in a try against another git server, which the script does not repeat, `--target claude` did set them up. A program is left out unless `--trust-bin` names its plugin.

## Credentials

APM takes the token of the `gh` that is signed in on the machine: `apm auth github.com` printed `using credential from gh-auth-token`. The trial searched for that token in everything that was fetched, in the lock files and in APM's home and cache, and found it nowhere. No git repository that APM keeps there has a sign-in in its settings either.

## What to keep in mind

For the command that takes skills over into a factory ([#97](https://github.com/pmkDev/agent-microbox-factory/issues/97)):

- **Take from `.agents/skills/` and never from `apm_modules/`,** which holds the whole plugin. It is the place to list from what else the plugin has.
- **Ask for the commit by its id.** Otherwise only the lock file holds it, and APM warns of an "unpinned" dependency.
- **`apm update` ended with 1 although it had worked,** because the plugin has an MCP server that the target cannot take. Its exit code does not say whether the skill was updated; the commit in the lock file does.
- **The hashes are APM's own.** [It checks no signature](https://microsoft.github.io/apm/enterprise/security/), so they show that a file is the one that was fetched and not who wrote it.

**Not tried:** a machine without `gh`, for example a CI job with a token of its own, and GitHub organisations with single sign-on.

## Decision

**Yes:** APM 1.0.2 does what the spec asks for. [`factory take-skills`](skills.md) is built on it.
