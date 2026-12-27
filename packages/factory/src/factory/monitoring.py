"""The state of AMP, as its Prometheus knows it, for the page (docs/page.md).

This is the one place that reads AMP past its run interface
(docs/adr/0005-page-behind-the-controller.md). AMP promises none of these names. So each number
stands alone, and one that is not there is None and never 0.
"""

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from factory.service import Service, ServiceError
from factory.state import now

# Three requests, each of which may take this long.
_PATIENCE_SECONDS = 5.0
# Prometheus itself asks AMP's services every 30 seconds.
_FRESH_SECONDS = 15.0
_NAMESPACE = "amp"
# Those that AMP gives a metrics port. When Prometheus no longer finds one, it says nothing at all
# about it, so that they are named here.
_SERVICES = ("amp-pii-service", "amp-exporter", "amp-rag-agent")

type Json = dict[str, Any]


@dataclass(frozen=True)
class _Number:
    id: str
    # Without the ending `_total`.
    metric: str
    # The label whose values are shown one by one.
    by: str | None = None
    # A value of this label that does not count.
    without: str | None = None


_NUMBERS = (
    _Number("runsWithoutSuccess", "amp_microbox_runs", by="status", without="succeeded"),
    _Number("modelErrors", "amp_rag_model_call_errors", by="status"),
    _Number("refusals", "amp_pii_refusals", by="reason"),
    _Number("denials", "amp_microbox_denials", by="kind"),
    _Number("secretViolations", "amp_microbox_secret_violations"),
    # Counts and kinds. The data itself is in no metric.
    _Number("personalData", "amp_pii_detections", by="entity_type"),
    # They are missing in every other number about runs.
    _Number("unreadableRuns", "amp_exporter_parse_errors", by="reason"),
)


@dataclass(frozen=True)
class Links:
    """Where the operator opens the details. None for one that the page does not name."""

    grafana: str | None
    langfuse: str | None


class Monitoring:
    def __init__(self, url: str | None, links: Links) -> None:
        """Without the address of a Prometheus there are only the links."""
        self._prometheus = None
        if url is not None:
            self._prometheus = Service(
                "AMP's Prometheus", url, through_proxy=False, timeout=_PATIENCE_SECONDS
            )
        self._links = {"grafana": links.grafana, "langfuse": links.langfuse}
        self._last: Json = {"status": "asking", "links": self._links}
        self._asked = -math.inf
        self._asking = threading.Lock()

    def state(self) -> Json:
        """What Prometheus said last. One caller at a time waits for it, however slow it is."""
        if self._prometheus is None:
            return {"status": "off", "links": self._links}
        if self._asking.acquire(blocking=False):
            try:
                if time.monotonic() - self._asked > _FRESH_SECONDS:
                    self._last = self._look(self._prometheus)
                    self._asked = time.monotonic()
            finally:
                self._asking.release()
        return self._last

    def _look(self, prometheus: Service) -> Json:
        names = "|".join(["up", *(f"{number.metric}_total" for number in _NUMBERS)])
        query = f'{{__name__=~"{names}",namespace="{_NAMESPACE}"}}'
        troubles: list[str] = []

        def ask[T](path: str, read: Callable[[Any], T]) -> T | None:
            try:
                return read(prometheus.ask_json("GET", path)["data"])
            except ServiceError as error:
                troubles.append(str(error))
            except (LookupError, TypeError, ValueError, AttributeError):
                troubles.append("AMP's Prometheus answered something that the factory cannot read")
            return None

        series = ask(f"/api/v1/query?{urlencode({'query': query})}", _series)
        counted = ask("/api/v1/targets/metadata", _counted)
        alerts = ask("/api/v1/alerts", _alerts)
        is_up = _is_up(series or [])
        return {
            "status": "unreachable" if series is None and alerts is None else "answers",
            "trouble": troubles[0] if troubles else None,
            "at": now(),
            "services": [
                {"name": name, "up": is_up.get(name)}
                for name in [*_SERVICES, *sorted(is_up.keys() - {*_SERVICES})]
            ],
            "numbers": [_count(number, series or [], counted or {}, is_up) for number in _NUMBERS],
            "alerts": alerts,
            "links": self._links,
        }


@dataclass(frozen=True)
class _Sample:
    labels: dict[str, str]
    value: float


def _series(data: Any) -> list[_Sample]:
    return [_Sample(dict(one["metric"]), float(one["value"][1])) for one in data["result"]]


def _counted(data: Any) -> dict[str, set[str]]:
    """By metric, the services that say they count it, also when they have counted nothing."""
    services: dict[str, set[str]] = {}
    for one in data:
        metric = str(one["metric"]).removesuffix("_total")
        services.setdefault(metric, set()).add(str(one["target"].get("job")))
    return services


def _alerts(data: Any) -> list[Json]:
    """The active ones. What they say is text of AMP's rules and of runs."""
    found: list[Json] = []
    for one in data["alerts"]:
        labels: Json = one["labels"]
        annotations: Json = one.get("annotations") or {}
        found.append(
            {
                "name": str(labels.get("alertname", "")),
                "severity": str(labels.get("severity", "")),
                "state": str(one["state"]),
                "summary": str(annotations.get("summary", "")),
                "since": str(one["activeAt"]),
            }
        )
    return sorted(found, key=lambda alert: (alert["since"], alert["name"]), reverse=True)


def _is_up(series: list[_Sample]) -> dict[str, bool]:
    """By service. One with several pods is up when all of them are."""
    services: dict[str, bool] = {}
    for one in series:
        if one.labels.get("__name__") == "up":
            name = one.labels.get("job", "")
            services[name] = services.get(name, True) and one.value == 1
    return services


def _count(
    number: _Number, series: list[_Sample], counted: dict[str, set[str]], is_up: dict[str, bool]
) -> Json:
    found = [one for one in series if one.labels.get("__name__") == f"{number.metric}_total"]
    parts: dict[str, float] = {}
    for one in found:
        part = one.labels.get(number.by, "") if number.by else ""
        if part != number.without:
            parts[part] = parts.get(part, 0) + one.value
    total: float | None = sum(parts.values())
    if not found:
        # A counter by kind has no sample before the first one of a kind. Only a service that is up
        # and says that it counts this has really counted nothing.
        services = counted.get(number.metric, set())
        total = 0 if services and all(is_up.get(name) for name in services) else None
    if total is None or not math.isfinite(total):
        return {"id": number.id, "total": None, "parts": []}
    largest_first = sorted(parts.items(), key=lambda part: (-part[1], part[0]))
    return {
        "id": number.id,
        "total": round(total),
        "parts": [
            {"name": name, "count": round(count)} for name, count in largest_first if name and count
        ],
    }
