# Decision records

One file per decision, `NNNN-short-title.md`, with status, date, context, decision and consequences. Each links the spec section it comes from. Decisions that touch AMP's runs build on [AMP's ADRs](https://github.com/pmkDev/agent-microbox-platform/tree/main/docs/adr), which the factory never overrides.

| ADR | Decision |
|---|---|
| [0001](0001-format-open-factory-spec-subset.md) | A factory is a directory in a strict subset of the Open Factory Spec 0.2.0, with one extension key, `x-amp` |
| [0002](0002-foreman-proposes-controller-decides.md) | The foreman, an agent in a box, proposes the next step; the controller decides and acts |
| [0003](0003-proof-of-a-bug-fix.md) | A bug fix is proven by two runs: a test that fails, then a fix that cannot touch it |
| [0004](0004-github-app-and-its-key.md) | A private GitHub App, its key as a mounted file; a deliberate exception to AMP's ADR-0006 |
| [0005](0005-page-behind-the-controller.md) | The page reads only from the controller; Prometheus is read past the run interface |
| [0006](0006-a-reviewer-only-reads.md) | Nothing that the author of a pull request wrote runs in its review |
| [0007](0007-proof-of-a-feature.md) | A feature is proven by its acceptance criteria: tests that exist and fail before it, then a build that cannot touch them |
| [0008](0008-versions-and-two-modes.md) | A version is approved by merging its version file; safe mode starts nothing else, free mode says so with each result |
