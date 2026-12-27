"""AMP's Prometheus as far as the controller asks it: it answers in the form of Prometheus 3."""

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

Labels = dict[str, str]
# The services and the metrics that each of them says it counts.
SERVICES = {
    "amp-pii-service": ["amp_pii_detections", "amp_pii_refusals"],
    "amp-exporter": [
        "amp_microbox_runs",
        "amp_microbox_denials",
        "amp_microbox_secret_violations",
        "amp_exporter_parse_errors",
    ],
    "amp-rag-agent": ["amp_rag_model_call_errors"],
}


@dataclass
class FakePrometheus:
    # Each with its name, its other labels and its value.
    samples: list[tuple[str, Labels, str]] = field(
        default_factory=lambda: [("up", {"job": name}, "1") for name in SERVICES]
    )
    counted: dict[str, list[str]] = field(default_factory=lambda: dict(SERVICES))
    alerts: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    # What is answered instead, by path: a status and a body.
    instead: dict[str, tuple[int, str]] = field(default_factory=dict[str, tuple[int, str]])
    before: Callable[[], object] = lambda: None
    asked: list[str] = field(default_factory=list[str])

    def __post_init__(self) -> None:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake.asked.append(self.path)
                fake.before()
                status, content = fake._answer(self.path)
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(content.encode())))
                    self.end_headers()
                    self.wfile.write(content.encode())
                except OSError:
                    pass  # nobody waited for it

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._server.block_on_close = False
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _answer(self, target: str) -> tuple[int, str]:
        url = urlsplit(target)
        if url.path in self.instead:
            return self.instead[url.path]
        match url.path:
            case "/api/v1/query":
                (query,) = parse_qs(url.query)["query"]
                selector = re.fullmatch(r'\{__name__=~"([\w|]+)",namespace="amp"\}', query)
                assert selector, query
                data: Any = {
                    "resultType": "vector",
                    "result": [
                        {
                            "metric": {"__name__": name, "namespace": "amp", **labels},
                            "value": [1798396000.0, value],
                        }
                        for name, labels, value in self.samples
                        if name in selector[1].split("|")
                    ],
                }
            case "/api/v1/targets/metadata":
                data = [
                    {"target": {"job": job}, "metric": metric, "type": "counter", "help": ""}
                    for job, metrics in self.counted.items()
                    for metric in metrics
                ]
            case "/api/v1/alerts":
                data = {"alerts": self.alerts}
            case _:
                return 404, "404 page not found"
        return 200, json.dumps({"status": "success", "data": data})
