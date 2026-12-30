# ADR-0001: A factory is a directory in a strict subset of the Open Factory Spec, with one extension key

- Status: accepted (maintainer decision, 2026-12-27, with the spec; the names inside `x-amp`, that every stage names its proof, and the parts marked below were decided with ticket [#2](https://github.com/pmkDev/agent-microbox-factory/issues/2))
- Date: 2026-12-27
- Spec: [Format](../spec/review-and-bugfix-factory.md#format)

## Context

A factory has to be reviewed, versioned and copied like code. The [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec) describes exactly such directories, is under the MIT license and has published JSON schemas. It is young (0.2.0), kept by one company, and covers much more than the factory can do: other code hosts, runners, scorers, shared components. It has no word for a proof, for limits or for protected files. What it does not define may only be added under a key with the prefix `x-`.

## Decision

- **The format is the Open Factory Spec 0.2.0**, checked against its published schemas. They are copied into this repository from one pinned commit, and CI compares the copy with that commit.
- **Only a subset is supported, and the rest is refused by name.** A file that uses a part the factory does not support is not used at all. The list is in [docs/factory-format.md](../factory-format.md). What the spec's table did not name was decided by the same rule, refuse what the controller cannot carry out: stages inside stages, gates, an automation that enters at a stage or overrides a worker, a harness, network policies.
- **One extension key, `x-amp`,** with a schema of its own: limits, test paths and protected paths of a factory, the proof of a stage, the AMP agent definition of a worker. Any other `x-` key is refused.
- **Every stage says which proof it needs,** also when it needs none. A forgotten line would otherwise be a stage without a proof.
- **What nothing uses is refused:** a file, a worker that is neither the foreman nor in a stage, a stage that cannot be reached; except a `README.md` at the top. Since [#97](https://github.com/pmkDev/agent-microbox-factory/issues/97) there is one file of our own, [`skill-sources.yaml`](../skills.md#where-it-came-from), which the Open Factory Spec does not have. Symbolic links are refused and not followed.
- **One command checks a directory** and starts nothing, so that a mistake shows in CI.

Rejected:
- A format of our own: nobody else could read it, and the hard parts would be the same.
- Ignoring what is not supported, with a warning: a factory would run without something its author relies on, for example a gate.
- Loading the schemas from GitHub when the command runs: the check would need a network and could change its answer from one day to the next.
- Reading `v1alpha1`, which most of Warp's own examples still use: it is not the published specification.

## Consequences

- A factory written for Warp does not run here without changes, and the command says which.
- A new version of the Open Factory Spec is a deliberate step: raise the pin, read the changes, decide on each new part. A test fails when the schemas of `factory.yaml`, a worker or an automation have a key, at any depth, that nobody decided on; it reads the definitions they share too. A changed meaning of a known key shows only to a reader.
- Supporting a part later is no break: a directory that is accepted today stays accepted.
