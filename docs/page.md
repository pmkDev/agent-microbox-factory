# The page

One web page on your machine that shows what the factories do: the work items, what came of them, and the log of a run while it goes on. It changes nothing, and the factory goes on without it.

![The page with two factories, their work items and runs](images/page-overview.png)

The picture shows made-up work items. The state of AMP and the costs are not on it yet ([#13](https://github.com/pmkDev/agent-microbox-factory/issues/13)).

## Starting it

1. **Give the controller a folder for its interface,** next to its state and not in it, with two more lines in the [command that starts it](controller.md#running-it):

   ```sh
   mkdir -p -m 700 "$HOME/.local/state/factory-page"
   ```

   ```sh
     --volume "$HOME/.local/state/factory-page:/run/page" \
     factory run … --interface /run/page/controller.sock
   ```

2. **Start the page,** as the same user, from the root of this repository. It needs Docker with Compose:

   ```sh
   export FACTORY_USER="$(id -u):$(id -g)" FACTORY_PAGE_DIR="$HOME/.local/state/factory-page"
   docker compose --file packages/page/compose.yaml up --build --detach
   ```

3. **Open <http://127.0.0.1:8090>.** `FACTORY_PAGE_PORT` sets another port.

`docker compose --file packages/page/compose.yaml down` ends it; it needs the two variables of step 2 too. It starts again with Docker, and it does not matter whether the page or the controller starts first.

## What it shows

| Part | From where |
|---|---|
| Factories with their limits | The files that the controller was started with |
| Work items with stage, runs, rework, duration and why one ended without a result; all that are in work, and the newest 200 others | The [evidence records](evidence-record.md) |
| The newest 100 runs of these, running ones first | The evidence records |
| The log of a run, also while it goes on | [AMP's run log](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#the-run-log), through the controller |

- **"Not started"** is work that waits, or whose release was overtaken by a new commit, an edit or a removed label: the record does not say which.
- **A log is gone** when AMP has restarted, or 90 days after the run. The page says so.
- **The log is what AMP recorded.** It holds what the agent read, personal data included.

## What it cannot do

```mermaid
flowchart LR
  B[Browser] -->|127.0.0.1:8090| D[door: passes bytes]
  D -->|Unix socket| P[page: no network]
  P -->|Unix socket, reads only| C[controller]
  C --> A[AMP]
  C --> G[GitHub]
```

- **The page reaches neither AMP nor GitHub.** Its container has no network, only the controller's socket. The reasons are in [ADR-0005](adr/0005-page-behind-the-controller.md).
- **The door reaches the page.** It has a network, because a port needs one, but AMP's address on this machine cannot be reached from it, and answers from the internet do not find back to it. Whether AMP's addresses inside its cluster can be reached from it was not tried. It gets neither the controller's socket nor anything else, and does not look at what it passes on.
- **Neither holds a credential** or sees the controller's state directory. The controller refuses a socket whose folder would bring it along.
- **The interface only reads.** It knows two requests, both `GET`: `/v1/overview`, and `/v1/runs/<run id>/log?from=<sequence>` for the runs of the factories. Other runs in the same AMP are not shown.
- **It holds up no work.** The controller answers in threads of its own, at most 16 requests at once.
- **Text from issues, agents and logs stays text.** The page's script makes nothing else of it, and the browser is told to refuse markup and scripts that come from anywhere but the page's own files.
- **Only this machine reaches it,** and only under the names `localhost` and `127.0.0.1`, so that no web page can read it under a name of its own. There is no login: every user and program of the machine can read it.

`packages/factory/tests/test_interface.py`, `packages/page/tests/test_page.py` and `t2_container.py` check this, the last one with the real containers and a browser.
