# ADR-0005: The page reads only from the controller, and Prometheus is read past the run interface

- Status: accepted (maintainer decision, 2026-12-27)
- Date: 2026-12-27
- Spec: [The page](../spec/review-and-bugfix-factory.md#the-page), [Boundary to AMP](../spec/review-and-bugfix-factory.md#boundary-to-amp)

## Context

The operator wants one page with factories, runs with their live log, and the state of AMP. AMP's run interface has no login: whoever reaches it can start and end runs ([AMP's ADR-0015](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/adr/0015-versioned-run-interface.md)). The numbers about the platform are not in that interface but in AMP's Prometheus, whose metric names AMP does not promise.

## Decision

- **The page is a small container of its own.** It holds no credential and reads from one place, a read-only interface of the controller.
- **The controller passes on what the page shows:** its own state, run logs from AMP and numbers from Prometheus. So the page needs no way to AMP or GitHub, and gets none.
- **Prometheus is the one exception to "only the run interface",** for reading. Because its names may change, the page treats each number as optional and shows what is there.
- **Reachable from the local machine only.** Details stay in Grafana, Langfuse and GitHub, behind links.
- **The factory works without the page.**

Rejected:
- The page calls AMP itself: it could start runs, and a mistake in a web page would be a way in.
- One container for controller and page: the part that serves a browser would sit next to the App's key.
- Grafana alone: it does not know tickets, stages and proofs.
- Numbers through the run interface: that would make AMP's metrics part of its contract, for one caller.

## Consequences

- The controller has one more duty, and a slow page request must not hold up its work.
- An AMP update can make a number disappear from the page. It does not break it.
- Access from another machine needs a login, which is a decision of its own.
