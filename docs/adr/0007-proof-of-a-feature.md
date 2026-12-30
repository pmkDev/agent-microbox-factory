# ADR-0007: A feature is proven by its acceptance criteria, with tests that exist before it

- Status: accepted (maintainer decision, 2026-12-30)
- Date: 2026-12-30
- Spec: [Proof of a feature](../spec/feature-factory.md#proof-of-a-feature)

## Context

The proof of a bug fix ([ADR-0003](0003-proof-of-a-bug-fix.md)) rests on wrong behaviour that a test can show. A feature has nothing yet, only what its ticket asks for. Green checks do not say that each thing the ticket asks for is there, and an agent that writes feature and tests together can bend the tests to what it built.

## Decision

1. **The criteria come from the ticket.** The controller reads the items with a checkbox under the heading "Acceptance criteria" itself, from the text that a person released. Without one that a test can prove, no run starts. An item that ends with "(by hand)" is for a person, and nothing calls it tested.
2. **Specified** (`x-amp.proof: specified`): one run writes the tests. Every test that it says fails is reported as failed by a check, read as strictly as in ADR-0003. At least one criterion has such a test, and no test that it says holds already is reported as failed. Outside the test paths the patch only adds lines: a test that calls something new needs an empty shell of it to run at all.
3. **Agreed:** another worker compares the tests with the ticket and finds nothing that must be fixed, before anything is built.
4. **Built:** another run builds the feature on top of that. It can touch no test, and every check passes.

The controller derives the state of each criterion from these facts and never from what an agent says.

Rejected:

- Criteria that an agent proposes: the person who releases the work would approve something they have not written.
- Asking a model at the end whether each criterion is met: that is the review's job, on top of the proof.
- Tests without shells: many would fail because they do not compile, which any test does without its feature.
- Taking "everything passes" as enough for a criterion: it would not show what the feature added.

## Consequences

- That a test shows its criterion stays a judgement. The run before the build is there for it, and nothing proves it.
- "Holds already" rests on no check reporting the test as failed. A runner that says nothing about a test it left out looks the same.
- The controller knows a test by its name, as in ADR-0003. A name that several tests share, or that stands only in a comment, can deceive it. What reads the tests has to look for that.
- An existing test may change only where a criterion asks for it. The worker names it, and the report shows both. Whether the criterion does ask for it is for a reader. A test that is gone goes to a person, as far as the controller knows how its runner writes one. A line that is only added can weaken a test too, for example by skipping it: only a reader finds that.
- A parser of Markdown reads the criteria, `markdown-it-py`. Patterns were tried first, and lost or invented criteria where the text was unusual.
- A line that only adds code can still change behaviour. Nothing but a reader finds that.
- A ticket that needs a new dependency or a protected file goes to a person.
- Refactorings have no place here: they change no behaviour, so no test fails before them.
- The parts come one after the other. So far the controller carries out 1 and 2 ([docs/controller.md](../controller.md#writing-the-tests-for-a-feature)).
