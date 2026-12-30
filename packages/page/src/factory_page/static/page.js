// What the controller's read-only interface says, as a page (docs/page.md).
//
// Titles, reasons and logs are text of strangers. All of it goes through `make`, which only ever
// makes text of it. The server's Content-Security-Policy refuses every other way.
"use strict";

const OVERVIEW_SECONDS = 5;
const LOG_SECONDS = 2;
const PLATFORM_SECONDS = 15;
const MOST_RUNS = 100;
// Enough to tell two states of a factory apart. The evidence record has the whole of it.
const SHORT_FINGERPRINT = 12;
// A longer text is folded.
const LONG = 1200;

const STATES = {
  running: ["Running", "live"],
  in_work: ["In work", "live"],
  not_started: ["Not started", "quiet"],
  done: ["Done", "good"],
  aborted: ["Ended without a result", "bad"],
};
const LIMITS = {
  workItemsAtOnce: (n) => `${count(n, "work item", "work items")} at once`,
  workItemsPerDay: (n) => `${count(n, "work item", "work items")} a day`,
  runsPerWorkItem: (n) => `${count(n, "run", "runs")} for one work item`,
  dollarsPerWorkItem: (n) => `${dollars(n)} for one work item`,
  correctionRounds: (n) => `${count(n, "correction", "corrections")} of the tests`,
  reworkRounds: (n) => `${count(n, "round", "rounds")} of rework`,
  ampRuns: (n) => `${count(n, "run", "runs")} in AMP at once`,
};
// What AMP's Prometheus counts, and since when it does.
const STORED = "all runs that AMP has stored";
const STARTED = "the time since the service started";
const NUMBERS = {
  runsWithoutSuccess: ["Runs that did not succeed", STORED],
  modelErrors: ["Failed model calls of the RAG agent", STARTED],
  refusals: ["Requests that the PII service refused", STARTED],
  denials: ["Denied connections and DNS queries of runs", STORED],
  secretViolations: ["Secrets sent to a wrong host, and blocked", STORED],
  personalData: ["Personal data that the PII service found", STARTED],
  unreadableRuns: ["Runs that the exporter could not read, missing above", STORED],
};
const ENTRIES = {
  system_prompt: "Instructions",
  user_message: "Task",
  model_message: "Agent",
  model_thinking: "Agent thinks",
  tool_call: "Tool call",
  tool_result: "Tool result",
  altered_history: "Altered history",
  model_error: "Model error",
  usage: "Tokens",
  process_start: "Program",
  process_exit: "Program ended",
  gap: "Missing",
};

const at = (id) => document.getElementById(id);
const wait = (seconds) => new Promise((done) => setTimeout(done, seconds * 1000));

/** An element with this class and these children. A child that is no element becomes text. */
function make(tag, kind, ...children) {
  const element = document.createElement(tag);
  if (kind) element.className = kind;
  element.append(...children.filter((c) => c !== null).map((c) => (c instanceof Node ? c : String(c))));
  return element;
}

function link(address, text) {
  const element = make("a", "foreign", text);
  // The address is the controller's, and still nothing but a web address becomes a link.
  if (/^(https?:\/\/|#)/.test(address)) element.href = address;
  if (!address.startsWith("#")) {
    element.target = "_blank";
    element.rel = "noopener noreferrer";
  }
  return element;
}

function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h`;
}

/** How long it took, or how long it has been going on: then it counts on. */
function span(from, to) {
  if (!from) return "";
  if (to) return duration((Date.parse(to) - Date.parse(from)) / 1000);
  const element = make("span", "live");
  element.dataset.since = from;
  tick(element);
  return element;
}

function tick(element) {
  element.textContent = duration((Date.now() - Date.parse(element.dataset.since)) / 1000);
}

const time = (moment) => (moment ? new Date(moment).toLocaleString([], { dateStyle: "short", timeStyle: "short" }) : "");
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** With all its digits, but two at least, as the controller writes it on GitHub. */
const dollars = (usd) => `$${usd.toFixed(6).replace(/0{1,4}$/, "")}`;

/** What AMP says it cost. What is not known is never shown as 0. */
function costOf(cost) {
  if (!cost) return "";
  if (cost.usd === null) return "unknown";
  return cost.incomplete ? `at least ${dollars(cost.usd)}` : dollars(cost.usd);
}

const runAddress = (run) => `#run=${encodeURIComponent(run.id)}`;

async function ask(target) {
  const answer = await fetch(target, { cache: "no-store" });
  const said = await answer.json();
  if (!answer.ok) throw new Error(said.error);
  return said;
}

// --- What the factories do -----------------------------------------------------------------------

let overview = null;
let drawn = "";

async function watch() {
  for (;;) {
    try {
      overview = await ask("/v1/overview");
    } catch (error) {
      say(overview ? "The controller does not answer. This is what it last said." : "The controller does not answer.", true);
      await wait(OVERVIEW_SECONDS);
      continue;
    }
    try {
      say(overview.stopped ? "Stopped by the operator: nothing starts until “factory resume”." : "The controller answers.", overview.stopped);
      draw();
    } catch (error) {
      say(`This page cannot show what the controller says: ${error.message}`, true);
    }
    await wait(OVERVIEW_SECONDS);
  }
}

function say(text, isTrouble) {
  if (at("health").textContent !== text) at("health").textContent = text;
  at("health").classList.toggle("trouble", isTrouble);
}

/** Only when something is new: whoever reads or selects something is not disturbed. */
function draw() {
  const news = JSON.stringify({ ...overview, now: null });
  if (news === drawn) return;
  drawn = news;
  const items = overview.workItems;
  at("mode").hidden = overview.mode !== "free";
  at("factories").replaceChildren(...overview.factories.map((factory) => drawFactory(factory, items)));
  at("items").replaceChildren(...items.map(drawItem));
  const notes = [];
  if (!items.length) notes.push("No work item so far. A label on GitHub starts one.");
  if (overview.workItemsTotal > items.length) notes.push(`The newest ${items.length} of ${overview.workItemsTotal}.`);
  if (overview.unreadableRecords) notes.push(`${count(overview.unreadableRecords, "record", "records")} cannot be read and ${overview.unreadableRecords === 1 ? "is" : "are"} missing here.`);
  at("items-note").textContent = notes.join(" ");
  const runs = items.flatMap((item) => item.runs.map((run) => ({ item, run })));
  const newest = (a, b) => (b.run.startedAt ?? "").localeCompare(a.run.startedAt ?? "");
  runs.sort((a, b) => Boolean(a.run.endedAt) - Boolean(b.run.endedAt) || newest(a, b));
  at("runs").replaceChildren(...runs.slice(0, MOST_RUNS).map(drawRun));
  at("runs-note").textContent = runs.length > MOST_RUNS ? `The newest ${MOST_RUNS} of ${runs.length}, running ones first.` : runs.length ? "" : "No run so far.";
  if (shown) drawRunHead(shown);
}

function drawFactory(factory, items) {
  const own = items.filter((item) => item.factory === factory.name);
  const counts = [["running", "running"], ["not_started", "not started"], ["done", "done"], ["aborted", "without a result"]].map(([state, text]) => {
    const states = state === "running" ? ["running", "in_work"] : [state];
    return make("span", "", make("b", "", own.filter((item) => states.includes(item.state)).length), text);
  });
  const { workItemsAtOnce, workItemsPerDay, runsPerWorkItem, dollarsPerWorkItem, correctionRounds, reworkRounds } = factory.limits;
  const rounds = [[LIMITS.correctionRounds, correctionRounds], [LIMITS.reworkRounds, reworkRounds]].filter(([, n]) => n != null).map(([text, n]) => `, ${text(n)}`);
  return make(
    "div", "",
    make("strong", "foreign", factory.name),
    make("span", "note foreign", factory.repositories.join(", ")),
    make("div", "counts", ...counts),
    make("div", "note foreign", `Fingerprint: ${factory.fingerprint ?? "unknown"}`),
    make("div", "note foreign", `Controller: ${factory.controllerVersion ?? "unknown"}`),
    make("span", "note", `Limits: ${workItemsAtOnce} at once, ${workItemsPerDay} a day, ${count(runsPerWorkItem, "run", "runs")}${dollarsPerWorkItem == null ? "" : ` and ${dollars(dollarsPerWorkItem)}`} each${rounds.join("")}`),
  );
}

const nameOf = (item) => `${item.repository}#${item.number}`;

function drawItem(item) {
  const [state, look] = STATES[item.state] ?? [item.state, ""];
  return make(
    "tr", "",
    make("td", "", link(item.url, nameOf(item)), make("div", "foreign", item.title ?? ""), make("div", "note foreign", `${item.factory}, released by ${item.releasedBy}, ${time(item.releasedAt)}`), item.fingerprint ? make("div", "note foreign", `Fingerprint: ${item.fingerprint.slice(0, SHORT_FINGERPRINT)}…`) : null, item.mode === "free" ? make("div", "bad", "Free mode") : null),
    make("td", `state ${look}`, state),
    make("td", "short foreign", item.stage ?? ""),
    make("td", "short", item.attempts),
    make("td", "short", item.reworkRounds),
    make("td", "short", item.durationSeconds !== null ? duration(item.durationSeconds) : item.runs.length ? span(item.foundAt, null) : ""),
    make("td", "", costOf(item.cost), item.cost && !item.endedAt ? " so far" : null),
    make("td", "", ...outcome(item)),
  );
}

function outcome(item) {
  const lines = [];
  if (item.abortReason) lines.push(make("div", "reason foreign", item.abortReason));
  if (item.findings) lines.push(make("div", "", `Findings: ${item.findings.mustFix} must fix, ${item.findings.optional} optional`));
  item.testReviews.forEach((found, i) => lines.push(make("div", "", `Review ${i + 1} of the tests: ${found.mustFix} must fix, ${found.optional} optional`)));
  for (const proof of item.proofs) lines.push(make("div", "foreign", `Proof “${proof.proof}” ${proof.holds ? "holds" : "does not hold"}`));
  if (item.mergedAt) lines.push(make("div", "", `Merged ${time(item.mergedAt)}`));
  if (!item.endedAt) {
    for (const hit of item.limitsHit) {
      const limit = LIMITS[hit.limit]?.(hit.allowed) ?? `${hit.limit} ${hit.allowed}`;
      lines.push(make("div", "note", `Reached a limit: ${limit}`));
    }
  }
  if (item.state === "not_started" && !item.limitsHit.length) lines.push(make("div", "note", "It waits, or its release no longer holds"));
  return lines;
}

function statusOf(run) {
  if (!run.endedAt) return ["Running", "live"];
  return [run.status ?? "unknown", run.status === "succeeded" ? "good" : "bad"];
}

function drawRun({ item, run }) {
  const [status, look] = statusOf(run);
  return make(
    "tr", "",
    make("td", "short", run.id ? link(runAddress(run), run.endedAt ? "Log" : "Live log") : "no answer from AMP"),
    make("td", "", link(item.url, nameOf(item))),
    make("td", "short foreign", run.stage ?? ""),
    make("td", "", make("span", "foreign", run.worker ?? "the checks alone"), run.model ? make("div", "note foreign", run.model) : null),
    make("td", `state foreign ${look}`, status),
    make("td", "short", time(run.startedAt)),
    make("td", "short", span(run.startedAt, run.endedAt)),
    make("td", "short", costOf(run.cost)),
  );
}

// --- The state of AMP -------------------------------------------------------------------------------

let drawnPlatform = "";

async function watchPlatform() {
  for (;;) {
    let platform;
    try {
      platform = await ask("/v1/platform");
    } catch (error) {
      platform = { status: "unknown" };
    }
    try {
      at("platform-note").textContent = PLATFORM[platform.status](platform);
      // As above, only when something is new.
      const news = JSON.stringify({ ...platform, at: null });
      if (news !== drawnPlatform) drawPlatform(platform);
      drawnPlatform = news;
    } catch (error) {
      at("platform-note").textContent = `This page cannot show what the controller says: ${error.message}`;
    }
    await wait(platform.status === "asking" ? OVERVIEW_SECONDS : PLATFORM_SECONDS);
  }
}

const PLATFORM = {
  off: () => "Not set up: the controller was started without the address of AMP’s Prometheus.",
  asking: () => "Asking AMP’s Prometheus…",
  unknown: () => "The controller does not answer.",
  unreachable: ({ trouble }) => `No numbers at the moment. ${trouble}`,
  answers: ({ at: moment, trouble }) => `Read ${time(moment)}.${trouble ? ` Something is missing: ${trouble}` : ""}`,
};

function drawPlatform(platform) {
  const { grafana, langfuse } = platform.links ?? {};
  const details = [[grafana, "Grafana", " for the numbers"], [langfuse, "Langfuse", " for the model calls"]]
    .filter(([address]) => address)
    .flatMap(([address, name, what], i) => [i ? ", " : "Details: ", link(address, name), what]);
  at("platform-links").replaceChildren(...details);
  at("platform").hidden = platform.status !== "answers";
  if (platform.status !== "answers") return;
  at("services").replaceChildren(...platform.services.map(drawService));
  at("alerts").replaceChildren(...drawAlerts(platform.alerts));
  at("numbers").replaceChildren(...platform.numbers.map(drawNumber));
}

function drawService({ name, up }) {
  const [state, look] = up === null ? ["no data", "quiet"] : up ? ["up", "good"] : ["down", "bad"];
  return make("li", "", make("span", "foreign", name), " ", make("span", `state ${look}`, state));
}

function drawAlerts(alerts) {
  if (alerts === null) return [make("li", "", "Active alerts: ", make("span", "state quiet", "no data"))];
  if (!alerts.length) return [make("li", "", "No active alert.")];
  return alerts.map((alert) =>
    make(
      "li", "",
      make("span", "state bad foreign", `${alert.state === "firing" ? "Alert" : `Alert (${alert.state})`}: ${alert.name}`),
      make("div", "foreign", alert.summary),
      make("div", "note foreign", [alert.severity, `since ${time(alert.since)}`].filter(Boolean).join(", ")),
    ));
}

function drawNumber({ id, total, parts }) {
  const [what, over] = NUMBERS[id] ?? [id, ""];
  return make(
    "tr", "",
    make("td", "", what),
    make("td", total === null ? "short quiet" : "short", total ?? "no data"),
    make("td", "foreign", parts.map((part) => `${part.count} ${part.name}`).join(", ")),
    make("td", "note", over),
  );
}

// --- The log of one run ---------------------------------------------------------------------------

// The id of the run whose log is shown.
let shown = null;
// Goes up with each change of the view, so that whatever still reads for an older one ends.
let view = 0;

function drawRunHead(id) {
  const found = overview?.workItems.flatMap((item) => item.runs.map((run) => ({ item, run }))).find(({ run }) => run.id === id);
  if (!found) {
    at("run-title").textContent = `Run ${id}`;
    at("run-facts").textContent = "";
    at("run-error").textContent = "";
    at("run-checks").replaceChildren();
    return;
  }
  const { item, run } = found;
  const [status, look] = statusOf(run);
  at("run-title").replaceChildren(link(item.url, nameOf(item)), " ", make("span", "foreign", item.title ?? ""));
  at("run-facts").replaceChildren(
    make("span", `state foreign ${look}`, status), " ",
    make("span", "foreign", [run.stage, run.worker, run.model, `run ${id}`].filter(Boolean).join(", ")), " ",
    span(run.startedAt, run.endedAt),
    run.cost ? `, cost: ${costOf(run.cost)}` : "",
  );
  at("run-error").textContent = run.error ?? "";
  at("run-checks").replaceChildren(
    ...run.checks.map((check) => make("li", "", "Check ", make("span", "foreign", check.name), " ", make("span", check.result === "passed" ? "good" : "bad", check.result))),
  );
}

async function followRun(id) {
  const mine = view;
  let next = 1;
  let programs = 0;
  at("log").replaceChildren();
  at("programs-count").textContent = "0";
  at("log-state").textContent = "Reading the log…";
  drawRunHead(id);
  while (view === mine) {
    let answer;
    try {
      answer = await ask(`/v1/runs/${encodeURIComponent(id)}/log?from=${next}`);
    } catch (error) {
      if (view !== mine) return;
      at("log-state").textContent = `No log at the moment: ${error.message}`;
      await wait(OVERVIEW_SECONDS);
      continue;
    }
    if (view !== mine) return;
    const isRunning = answer.status === "running";
    if (answer.gone) {
      at("log-state").textContent = next > 1 ? "AMP no longer has this log. This is what was read before." : "AMP no longer has this log.";
      return;
    }
    if (answer.entries.length) {
      next = answer.entries.at(-1).sequence + 1;
      programs += answer.entries.filter(isProgram).length;
      at("programs-count").textContent = programs;
      at("log").append(...answer.entries.map(drawEntry));
      if (at("follow").checked) window.scrollTo(0, document.body.scrollHeight);
      at("log-state").textContent = isRunning ? "Live" : "Reading the log…";
      continue;
    }
    if (!isRunning) {
      at("log-state").textContent = next > 1 ? "The run has ended. This is the whole log." : "The run has ended and left no log.";
      return;
    }
    at("log-state").textContent = next > 1 ? "Live" : "Live. Nothing in the log yet.";
    await wait(LOG_SECONDS);
  }
}

const isProgram = (entry) => entry.type === "process_start" || entry.type === "process_exit";

function drawEntry(entry) {
  const kind = isProgram(entry) ? "program" : entry.type === "model_message" ? "message" : "";
  const text = textOf(entry);
  const moment = make("time", "", entry.ts ? new Date(entry.ts).toLocaleTimeString() : "");
  const body = make("pre", "foreign", text);
  const isFolded = text.length > LONG || entry.type === "system_prompt";
  const what = isFolded ? make("details", "", make("summary", "foreign", `${text.slice(0, 160).split("\n")[0]}… (${text.length} characters)`), body) : body;
  const isBad = entry.type === "model_error" || entry.type === "gap" || entry.is_error === true;
  return make("li", kind, make("div", `who foreign ${isBad ? "bad" : ""}`, ENTRIES[entry.type] ?? entry.type, moment), what);
}

const asText = (value) => (typeof value === "string" ? value : JSON.stringify(value, null, 1) ?? "");

function textOf(entry) {
  switch (entry.type) {
    case "tool_call": {
      const input = entry.input !== null && typeof entry.input === "object" ? Object.entries(entry.input).map(([name, value]) => `${name}: ${asText(value)}`).join("\n") : asText(entry.input);
      return `${entry.tool}\n${input}`;
    }
    case "usage":
      return `${entry.model ?? "unknown model"}: ${entry.input_tokens} in, ${entry.output_tokens} out, ${entry.cache_read_tokens} from the cache`;
    case "process_start":
      return Array.isArray(entry.argv) ? entry.argv.join(" ") : asText(entry.exe);
    case "process_exit":
      return entry.signal ? `signal ${entry.signal}` : `exit code ${entry.exit_code ?? "unknown"}`;
    default:
      // A later AMP can have entries that this page does not know.
      return typeof entry.text === "string" ? entry.text : asText(entry);
  }
}

// --- Which of the two is shown ----------------------------------------------------------------------

function go() {
  view += 1;
  shown = location.hash.match(/^#run=([\w-]+)$/)?.[1] ?? null;
  at("overview").hidden = shown !== null;
  at("run").hidden = shown === null;
  if (shown !== null) followRun(shown);
  else window.scrollTo(0, 0);
}

at("programs").addEventListener("change", (event) => at("log").classList.toggle("programs", event.target.checked));
window.addEventListener("hashchange", go);
setInterval(() => document.querySelectorAll("[data-since]").forEach(tick), 1000);
go();
watch();
watchPlatform();
