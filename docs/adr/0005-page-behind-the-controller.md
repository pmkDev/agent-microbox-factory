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

### How it is built (2026-12-27, [#12](https://github.com/pmkDev/agent-microbox-factory/issues/12))

Two containers instead of one was decided by Claude while building it, not by the maintainer, and is easy to change.

- **The controller's interface is a Unix socket in a folder of its own,** which is mounted into the page's container. A port on the loopback address would be reachable for every program and web page of the machine, but not for a container without the machine's network.
- **The page's container has no network at all** (`network_mode: none`). That is the only setting of Docker under which it provably reaches neither AMP nor GitHub: a container that publishes a port has a way out, and in an `internal` network Docker publishes none (tried with Docker 29).
- **So the browser comes in through a second small container, the door.** It has the port, passes bytes to the page's socket and looks at none of them. Both run from one image and start with one command. The door is not cut off from networks as strictly as the page: what it lacks is anything to be talked into.

Rejected: one container with a network, whose program is trusted to call nobody. The controller as the door: the part that serves a browser would sit next to the App's key again.

### How Prometheus is read (2026-12-27, [#13](https://github.com/pmkDev/agent-microbox-factory/issues/13))

Decided by Claude while building it, and easy to change:

- **Alerts come from Prometheus too, not from Alertmanager.** So there is one address to reach. What Alertmanager alone knows, silences and AMP's test alert, is not on the page.
- **Only while somebody looks,** in the threads of the interface, one request at a time. The controller's work never asks for these numbers and decides nothing by them.
- **0 only when AMP says 0.** A counter by kind has no sample before its first event. Prometheus still lists it for the service, and that service has to be up.

## Consequences

- The controller has one more duty, and a slow page request must not hold up its work.
- An AMP update can make a number disappear from the page. It does not break it.
- Access from another machine needs a login, which is a decision of its own.
