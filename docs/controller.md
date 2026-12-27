# The controller

The controller is the program that carries out a factory: it finds work on GitHub, has it done by [AMP](https://github.com/pmkDev/agent-microbox-platform) and says on GitHub what came of it. It runs as one container next to AMP.

**A review can be forged by the author of the pull request.** When its `.amp.toml` names lockfiles, AMP installs the packages in the reviewer's box, and an install script there can write the findings ([#27](https://github.com/pmkDev/agent-microbox-factory/issues/27)). It gets no credential and no way out of the box.

**So far it can carry out a review factory, for trying it out.** It does not check yet who set a label and keeps no limits ([#5](https://github.com/pmkDev/agent-microbox-factory/issues/5)): everyone who may set labels in a target repository can start runs, as many as they like. A new commit in a labelled pull request starts a new one. Do not let it work on a repository that matters before that ticket is done.

## What it does

```mermaid
sequenceDiagram
  participant G as GitHub
  participant C as Controller
  participant A as AMP
  loop every minute
    C->>G: open pull requests?
  end
  G-->>C: one has the factory's label
  C->>G: its patch, and its commit with git
  C->>A: the commit as a git bundle, a task
  A-->>C: the run has ended, its patch
  C->>G: a review of that commit
```

1. **It asks GitHub every minute** for the open pull requests of the factory's repositories. Nothing calls it, so it needs no open port.
2. **A pull request with all labels of a trigger** gets one review for each commit. When several automations fit, the first by name gives the prompt. Whether a commit has been dealt with is on GitHub: it has a review by the App. So a restart repeats no review; only a run that was going on starts again.
3. **The run gets** the commit's files without their history, and a task: the worker's prompt, its skills, the prompts of the stage and of the automation, the pull request's title and its patch. The author's description is left out. Claude Code starts in its safe mode and without the settings of a project, so it takes no hooks, settings, instructions or tools from the pull request's files (`.claude/`, `CLAUDE.md`, `.mcp.json`). A run ends when it has cost $2. That limit is fixed for now.
4. **The run ends**, and the controller posts the findings, or why there are none. It does not repeat a run that failed.

Every review is a comment. There is no code that approves, asks for changes or merges.

| Said on the pull request instead of findings | Why |
|---|---|
| The patch is too large | A task has at most 64 KiB in AMP, the prompts and the patch together. |
| AMP refused the run | For example because it has no agent definition of this name. |
| The run ended as `<status>` | It failed; the [status](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#statuses) is AMP's. `unknown_run`: AMP restarted and forgot it. |
| Another model answered than the factory names | The worker's `model` is compared with what AMP saw. When AMP does not know, the findings are posted and the review says so. |
| The run left no findings | The file is missing or breaks the schema below. It is also missing when the repository's `.gitignore` hides `.factory/`. |
| The findings are too long for a review | GitHub takes 65,536 characters. |
| The text holds something that looks like a credential | It is not posted. |

When GitHub or AMP does not answer, is overloaded or, in AMP's case, was killed, the controller tries again a minute later.

## The findings file

Only a patch leaves a box. So the reviewer writes one file, `.factory/findings.json`, and the controller discards the rest of the patch:

```json
{
  "schemaVersion": 1,
  "findings": [
    {
      "file": "src/price.py",
      "line": 12,
      "problem": "The price can be negative.",
      "consequence": "A customer gets money for buying.",
      "mustFix": true
    }
  ]
}
```

Its schema is [`findings.schema.json`](../packages/factory/src/factory/schemas/findings.schema.json); the task holds it too. The texts are shown in code blocks, so that no link, mention or image comes out of them. A file that is already in the pull request does not count.

## Running it

You need:

- **A factory directory** whose worker names an agent definition that your AMP has (`x-amp.agent`).
- **AMP** in full mode on the same machine, [reachable](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#reaching-it) on its loopback address.
- **A GitHub App** ([ADR-0004](adr/0004-github-app-and-its-key.md)), installed in the target repositories, with the rights `Contents: read` and `Pull requests: write`. The controller asks for tokens with one of the two each, for one repository, also when the App has more.
- **The App's private key** as a file that only you can read.

```sh
docker build --file packages/factory/Dockerfile --tag factory .
docker run --rm --name factory --network host \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  --volume "$HOME/.config/factory/app-key.pem:/run/factory/app-key.pem:ro" \
  --volume "<factory directory>:/run/factory/directory:ro" \
  factory run /run/factory/directory --app-id <id> --key-file /run/factory/app-key.pem
```

- `--network host`: AMP listens on the loopback address of the machine.
- `--user`: your own user, who can read the key file.
- `docker stop factory` ends it. A run that is going on goes on in AMP, without a review.

| Option | Default | |
|---|---|---|
| `--app-id` | required | The App's id, from its settings. |
| `--key-file` | required | The App's private key. It is read once, at the start. |
| `--amp-url` | `http://127.0.0.1:8080` | |
| `--github-api-url`, `--github-url` | GitHub's | For the tests, and for a GitHub of your own. |
| `--poll-seconds` | 60 | The time between two looks. |

An address that is not on this machine must begin with `https://`. The controller logs what it does to standard error. A directory that `factory check` accepts can still be refused, with the part that the controller [cannot carry out yet](factory-format.md#what-the-controller-carries-out-so-far).

## The key and the tokens

- No box gets a credential: neither the task nor the bundle holds one, and AMP is never told of them.
- The key is no option and no environment variable, only the path of its file is. The build of the image lets in no file but the program's own (`packages/factory/Dockerfile.dockerignore`).
- git gets a token that can only read the files of this repository, in the environment of its one process. It lives an hour at most.
- Redirects are not followed, so a token goes to no other address.

Tests look for the key, its signatures and the tokens in everything that leaves the controller (`packages/factory/tests/test_controller.py`, `t2_container.py`).
