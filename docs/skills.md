# Skills from elsewhere

A **foreign skill** is one that was taken from a source outside of the repository, for example from a marketplace. [APM](https://github.com/microsoft/apm) fetches it, `factory take-skills` copies it into a factory, and a person commits the files. From then on the factory needs neither the source nor APM.

**A skill is an instruction to your agents,** and whoever wrote it steers them. Read it before you commit it. What holds whatever it says is the limits of the box, the proofs and that no agent merges.

## From a marketplace to the committed files

On your own machine, with your own access to the source. APM 1.0.2 is [the version that was tried](apm-trial.md).

1. **Fetch,** in an empty folder outside of the repository. Name the commit, so that you know what you get:

   ```sh
   mkdir /tmp/fetched && cd /tmp/fetched
   apm marketplace add <address> --name <marketplace> --ref main
   apm install <plugin>@<marketplace>#<commit> --skill tdd --target agent-skills --only apm
   ```

   Without a marketplace, `apm install <address of the repository>#<commit>` with the same options does it.

2. **Take over,** in the repository with the factory:

   ```sh
   uv run --locked factory take-skills factories/bugfix /tmp/fetched --skill tdd --worker implementer
   ```

   Without `--worker` the skill is for all workers. `--skill` can be given several times.

3. **Read and commit** what `git diff` shows: the skill's folder and `skill-sources.yaml`.

The command prints what it took, from where and under which licence, and what else the plugin has. That stays out: hooks, MCP servers, programs, other skills. When a repository or a plugin is itself the skill, its other parts stay out as well: everything hidden, `agents/`, `bin/`, `commands/`, `hooks/` and `skills/`. Of a single skill that was fetched by its path, only what is hidden and `hooks/` stay out. With a plugin's manifest, which can point to any file, only its texts, `scripts/`, `references/` and `assets/` come along. A program in a `bin/` inside a skill is something that APM itself leaves out: the command names it, and a skill that calls it does not work.

```text
workers/implementer/skills/tdd from github.com/mattpocock/skills at <commit>, skills/engineering/tdd, MIT (new)
not taken from github.com/mattpocock/skills:
  skills: skills/engineering/ask-matt, skills/engineering/code-review, …
  the rest: .claude-plugin/, LICENSE, README.md, docs/, …
```

**A newer commit** goes the same way and replaces the skill. The diff shows what changed in its text.

**A [version](versions.md) of the factory** takes foreign skills only from allowed sources, and none that a reviewer shares with a worker whose work it reads.

## What it refuses

Then nothing in the factory changes, also when only one of several skills is refused:

- **A skill that the [format](factory-format.md#skills) refuses,** for example one with `disable-model-invocation`, or one that makes the task too long. The command checks the whole factory as `factory check` does.
- **Files that are not those that APM fetched,** by the hashes in its lock file, and symbolic links.
- **A source without an exact commit,** such as a folder on your machine, and one that APM replaced by another.
- **To overwrite your own work:** a skill of the same name that is not from elsewhere, or a foreign one that was changed by hand. Remove its folder first.

## Where it came from

`skill-sources.yaml` at the top of the factory says it for each foreign skill. The command writes the file; its format is [`skill-sources.schema.json`](../packages/factory/src/factory/schemas/skill-sources.schema.json).

```yaml
schemaVersion: 1
skills:
  workers/implementer/skills/tdd:
    source: github.com/mattpocock/skills   # the host and the repository there
    commit: <40 characters>
    path: skills/engineering/tdd           # there
    license: MIT                           # null when neither the skill nor its plugin names one
    digest: <64 characters>                # over its files as they were fetched
```

- **A change by hand shows:** `factory check` says `changed by hand since`, and the evidence record has `changedByHand`. The factory can still be used. To make the skill your own, delete its entry.
- **When you remove a skill,** delete its entry too. An entry without a skill is refused.
- **The agents are not told** where a skill came from. The file is part of the [fingerprint](factory-format.md#fingerprint) and not of the [behaviour digest](factory-format.md#behaviour-digest).
- **It is a note and no proof.** Whoever can change the factory can change the file as well, and APM checks no signature.
- **The licence's text** comes along as `LICENSE` in the skill's folder when the plugin has one, because APM copies it there. Whether you may pass the skill on is for you to check.

The [evidence record](evidence-record.md#finding-the-work-of-one-skill) of each work item lists the foreign skills with their commits.

## Credentials

Only APM on your machine signs in to a source. The controller neither contains APM nor fetches a skill, so no credential for a source is in its image, its state, its log or a task. An address with a sign-in in it is refused in `skill-sources.yaml`.
