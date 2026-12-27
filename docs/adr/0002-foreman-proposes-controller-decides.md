# ADR-0002: The foreman proposes, the controller decides

- Status: accepted (maintainer decision, 2026-12-27)
- Date: 2026-12-27
- Spec: [Foreman and controller](../spec/review-and-bugfix-factory.md#foreman-and-controller), [Boundary to AMP](../spec/review-and-bugfix-factory.md#boundary-to-amp)

## Context

Somebody has to decide after each run how a ticket goes on. A fixed script cannot react to what it did not foresee. An agent can, but it reads the issue, and an issue in a public repository can hold instructions from anyone. The Open Factory Spec asks for a foreman, a worker that drives the blueprint.

## Decision

- **The foreman is an agent and works in a box** like every other agent: no GitHub credential, no way to AMP's interface. Its answer is a file in the patch of its run: one step, the task for it and a reason, or a question for a person, or giving up.
- **The controller is a program and the only part with rights.** It starts runs, talks to GitHub, keeps the limits and judges the proof. It checks the foreman's file against a schema and discards everything else in the patch.
- **It offers only what is allowed now:** steps that the blueprint names and whose required proof holds. A proposal outside that list is refused once with the reason. The second one ends in `ready-for-human`.
- **It asks only where there is a choice.** A stage with one way on needs no foreman run. After a review of the draft the findings decide between rework and end, so no foreman is asked either (decided with ticket [#11](https://github.com/pmkDev/agent-microbox-factory/issues/11)).
- **Nobody judges their own work.** After a run of the foreman itself no foreman is asked (decided with ticket [#9](https://github.com/pmkDev/agent-microbox-factory/issues/9)).
- **It does not merge or approve,** and has no code that could.

Rejected:
- An agent that calls GitHub and AMP itself, with instructions to be careful: a hidden instruction in an issue would then act with its rights.
- A program alone: it could not interpret a failed attempt or phrase a better task.
- Letting the foreman declare a proof as met: then a red test would be a matter of opinion.

## Consequences

- The worst that a hidden instruction can do to the foreman is a bad choice among allowed steps, and a badly phrased task. Limits bound what that costs.
- A decision costs a run, and with it time and money. Its reason is in the evidence record.
- An attempt without a proof leads to the foreman, and not at once to a person. What another run cannot change ends at once: a red baseline, a protected file, the wrong model, a run that the operator stopped.
- The conditions in a blueprint (`when`) are text for the foreman. The controller enforces the proof of a stage, not these sentences.
