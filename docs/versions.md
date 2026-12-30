# Versions of a factory

A **version** is a state of a factory that somebody approved. A **version file** says what it consists of: the fingerprint, the foreign skills with their sources, and the trials that it passed. `factory version` writes the file, a person commits it, and **merging it is the approval.** So your rules on GitHub decide who may approve and how many people it takes.

In [safe mode](#safe-mode-and-free-mode) the controller starts only what such a file approves.

## Making a version

1. **Try the factory,** if there is a [kind of trial](../trials/README.md) for it. With a real model that costs money:

   ```sh
   uv run --locked factory trial factories/bugfix trials/bugfix --repeat-failed --result /tmp/trial.json
   ```

2. **Write the file:**

   ```sh
   uv run --locked factory version factories/bugfix --trial /tmp/trial.json
   ```

   It is `factories/bugfix.version.json`, next to the directory. It cannot lie in it, because a fingerprint cannot contain itself. One that is there already is replaced; git has the old one.

3. **Commit the factory and its version file** and open a pull request. The command prints the fingerprint, the foreign skills, the trials and what no trial covers.

A version is made when somebody wants one, not with every change. In between, the directory may be ahead of the file. A git tag can give a version a name for people.

**A new trial is only needed for another [behaviour](factory-format.md#behaviour-digest).** After a change of a limit or a path, call the command again with the same result, so keep that file. It is also in the version file, under `trials`.

## What the command refuses

It leaves the old file as it is. A factory that `factory check` refuses, or that the controller cannot carry out, has no version. Otherwise the command names all of these at once:

- **No passed trial,** when there is a kind of trial for the factory.
- **A trial that does not count:** with another behaviour, a failed case, a case that was not tried, without the skills or without a real model. Also a result that contradicts itself, and two for the same trial set.
- **A foreign skill from a source that is not allowed** ([below](#allowed-sources)).
- **A foreign skill that was changed by hand.** It is no longer what its source has. Take it again, or make it your own by deleting its entry in `skill-sources.yaml`.
- **A foreign skill that a reviewer shares with a worker whose work it reads.** One bad text could mislead both. The command looks for the same source and path, at any commit, and for the same files from another source. It cannot see that a skill was renamed, or changed in a copy of its repository.

**Between two factories the last rule is yours to keep:** the command sees one factory at a time. The review factory reads the drafts of the bugfix and the feature factory, so give its reviewer no foreign skill that the workers there have.

## Safe mode and free mode

The operator chooses at each start of the controller, with an option of [`factory run`](controller.md#running-it). It holds for all factories of that start.

| | `--safe-mode` | `--free-mode` |
|---|---|---|
| Version file | has to be there and to match | not looked at |
| Trial | passed, with this behaviour | not needed |
| Something differs | no factory starts | everything starts |
| Warning | none | at the start, on the page, and in each pull request, each review, each comment for a rework and each result on an issue |

- **Without either option nothing is checked,** and the start says so. Safe mode becomes the default when the shipped factories have version files ([#101](https://github.com/pmkDev/agent-microbox-factory/issues/101)).
- **Free mode is for trying things out:** any skill, from any source, at any state. Nothing in a factory or a version file can switch it on, so no pull request can take the protection away.
- **Safe mode names every factory that does not match,** what differs and what to do. After a change of a limit or a path it asks for a new version file and says that no new trial is needed.
- **What no trial covers,** such as the stages of the feature factory, is named at the start and keeps nothing from starting.
- **It trusts the version file,** because whoever merged it approved it. It does not look at the list of allowed sources again.
- **The fingerprint is recorded in each mode.** The [evidence record](evidence-record.md) names the mode too, and [the page](page.md) shows free mode.
- **Work that free mode had a part in keeps the warning,** also when a controller in safe mode ends it. Safe mode names at its start the work that began without it; that ends with the instructions it began with.

In the container, mount the folder with the factory and its version file, not only the factory's directory:

```sh
  --volume "$PWD/factories:/run/factory/factories:ro" \
  factory run /run/factory/factories/review --safe-mode …
```

## Going back

1. **Check out the version before,** the factory's directory and its version file from the same commit: `git checkout <commit> -- factories/bugfix factories/bugfix.version.json`. Or keep a second checkout.
2. **Start the controller with it.** It needs no new trial, because the file has the old one.

**Issues that are in work end with the instructions they began with,** and their record keeps that fingerprint. New work gets the old version. To stop the bad version at once, use [`factory stop`](controller.md#restart-and-stop) and take the issues out of the factory's hands yourself.

**An older controller is something else.** It may refuse to start with the state directory of a newer one (`is not a state of the factory`), because it does not know a field in it, and it may refuse a factory or a record with something newer. So go back with the factory and keep the controller. If the controller itself is the problem, let the work end first, then give the older one an empty state directory and keep the other one, which has the evidence records.

## Allowed sources

`allowed-skill-sources.yaml` lies next to the factories, so `factories/allowed-skill-sources.yaml` for the shipped ones. `--allowed-sources` names another one, and the command prints which one it used. Without the file, no foreign skill is allowed.

```yaml
schemaVersion: 1
sources:
  - github.com/mattpocock/skills   # as in skill-sources.yaml, upper and lower case included
```

It is a file of its own, so that a new source is a decision of its own: a `CODEOWNERS` file can ask for a certain reviewer when it changes. It is read when a version is written, and it says nothing about a skill's content.

## The format

[`version-file.schema.json`](../packages/factory/src/factory/schemas/version-file.schema.json) has the details, [`allowed-skill-sources.schema.json`](../packages/factory/src/factory/schemas/allowed-skill-sources.schema.json) those of the list.

| Part | Content |
|---|---|
| `factory` | The factory's name |
| `fingerprint` | [Of the directory](factory-format.md#fingerprint) |
| `behaviour` | [The behaviour digest](factory-format.md#behaviour-digest) |
| `foreignSkills` | For each its folder in the factory, source, commit, path there and licence |
| `trials` | The results as [`factory trial`](../trials/README.md#the-result) wrote them: the set with its digest, the behaviour, the controller's version, each case and whether it was repeated, the cost, the date |
| `notTried` | The stages at which an agent works and that no kind of trial covers, and the foreman |

**Neither the file nor the trials in it are signed.** Who writes them could make them up, so the person who merges trusts the author.
