# The page

One web page on your machine that shows what the factories do: the work items, what came of them, and the log of a run while it goes on. It changes nothing, and the factory goes on without it.

![The page with two factories, their work items and runs](images/page-overview.png)

The picture shows made-up work items and numbers.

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

4. **For the [state of AMP](#the-state-of-amp),** if your AMP has its monitoring: make its Prometheus reachable on this machine, and start the controller with its address, `--prometheus-url http://127.0.0.1:9090`. The other two commands make the page's links to Grafana and Langfuse work ([passwords](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/setup.md#reaching-the-monitoring)):

   ```sh
   k3s kubectl port-forward --namespace amp-monitoring svc/amp-prom-prometheus 9090:9090 &
   k3s kubectl port-forward --namespace amp-monitoring svc/amp-grafana 3001:80 &
   k3s kubectl port-forward --namespace amp-monitoring svc/amp-langfuse-web 3000:3000 &
   ```

   Without this the page shows everything else. `--grafana-url` and `--langfuse-url` name other addresses for the links, and give the page these links without a Prometheus too.

`docker compose --file packages/page/compose.yaml down` ends it; it needs the two variables of step 2 too. It starts again with Docker, and it does not matter whether the page or the controller starts first.

## What it shows

| Part | From where |
|---|---|
| Factories with their limits, their [fingerprint](factory-format.md#fingerprint) and the [version of the controller](controller.md#which-version-did-it) | The files that the controller was started with, and the controller itself |
| Work items with stage, runs, the fingerprint of the factory that they began with, rework, reviews of the tests of a feature, duration, [cost](controller.md#cost) and why one ended without a result; all that are in work, and the newest 200 others | The [evidence records](evidence-record.md) |
| The newest 100 runs of these, running ones first | The evidence records |
| The log of a run, also while it goes on | [AMP's run log](https://github.com/pmkDev/agent-microbox-platform/blob/main/docs/run-interface.md#the-run-log), through the controller |
| The state of AMP | AMP's Prometheus, through the controller |

- **Free mode** is said at the top of the page and at each work item that it had a part in ([versions.md](versions.md#safe-mode-and-free-mode)).
- **"Not started"** is work that waits, or whose release was overtaken by a new commit, an edit or a removed label: the record does not say which.
- **The stage** is that of the last run. A draft that waits for its [review](controller.md#rework-after-a-review) is shown at the stage before it, as in work.
- **A log is gone** when AMP has restarted, or 90 days after the run. The page says so.
- **The log is what AMP recorded.** It holds what the agent read, personal data included.

### The state of AMP

The controller asks AMP's Prometheus at most every 15 seconds, and only while somebody looks at the page.

| Shown | Counted over |
|---|---|
| Whether the PII service, the exporter and the RAG agent are up. AMP's other services have no metrics, so the page says nothing about them | now |
| Active alerts | now |
| Runs that did not succeed, by status; denied connections and DNS queries; secrets that were sent to a wrong host and blocked; runs whose files the exporter could not read, by reason | all runs that AMP has stored, also those that others started |
| Failed model calls of the RAG agent, requests that the PII service refused, and personal data that it found, by kind | the time since that service started |

- **"No data" is not 0.** AMP does not promise the names of its metrics, so each number stands alone: one that Prometheus does not have is shown as missing. 0 is shown when AMP says so: with a sample, or because a service that is up lists the counter and has no sample for it yet.
- **A run that the exporter could not read** is in none of the other numbers about runs, so these can be too low.
- **While a service is down** its numbers are missing, and so are alerts that rest on them.
- **Personal data is counted, not shown.** The page gets the number and the kind, such as `EMAIL_ADDRESS`. A text that the service sees twice, once for the model and once for the traces, counts twice. Alerts are shown as AMP words them.
- **A Prometheus that is slow or gone** holds up neither the work nor the rest of the page. One request at a time waits for it, at most 5 seconds without a word for each of three questions.

## What it cannot do

```mermaid
flowchart LR
  B[Browser] -->|127.0.0.1:8090| D[door: passes bytes]
  D -->|Unix socket| P[page: no network]
  P -->|Unix socket, reads only| C[controller]
  C --> A[AMP]
  C -->|reads| M[AMP's Prometheus]
  C --> G[GitHub]
```

- **The page reaches neither AMP, its Prometheus nor GitHub.** Its container has no network, only the controller's socket. The reasons are in [ADR-0005](adr/0005-page-behind-the-controller.md).
- **The door reaches the page.** It has a network, because a port needs one, but AMP's address on this machine cannot be reached from it, and answers from the internet do not find back to it. Whether AMP's addresses inside its cluster can be reached from it was not tried. It gets neither the controller's socket nor anything else, and does not look at what it passes on.
- **Neither holds a credential** or sees the controller's state directory. The controller refuses a socket whose folder would bring it along.
- **The interface only reads.** It knows three requests, all `GET`: `/v1/overview`, `/v1/platform`, and `/v1/runs/<run id>/log?from=<sequence>` for the runs of the factories. Other runs in the same AMP are not shown.
- **It holds up no work.** The controller answers in threads of its own, at most 16 requests at once.
- **Text from issues, agents, logs and alerts stays text.** The page's script makes nothing else of it, and the browser is told to refuse markup and scripts that come from anywhere but the page's own files.
- **Only this machine reaches it,** and only under the names `localhost` and `127.0.0.1`, so that no web page can read it under a name of its own. There is no login: every user and program of the machine can read it.

`packages/factory/tests/test_interface.py`, `test_monitoring.py`, `packages/page/tests/test_page.py` and `t2_container.py` check this, the last one with the real containers and a browser.
