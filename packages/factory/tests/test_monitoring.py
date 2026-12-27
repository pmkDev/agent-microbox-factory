"""The state of AMP on the controller's read-only interface (docs/page.md)."""

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from factories import EXAMPLES, Start, leaves
from fake_amp import FakeAmp
from fake_github import FakeGitHub
from fake_prometheus import FakePrometheus
from interface_client import Interface

REVIEW = EXAMPLES / "review"
UP = [("up", {"job": name}, "1") for name in ("amp-pii-service", "amp-exporter", "amp-rag-agent")]


@pytest.fixture
def prometheus() -> Iterator[FakePrometheus]:
    fake = FakePrometheus()
    yield fake
    fake.close()


@pytest.fixture
def interface(tmp_path: Path) -> Interface:
    folder = tmp_path / "page"
    folder.mkdir()
    return Interface(folder / "controller.sock")


def options(interface: Interface, prometheus: FakePrometheus) -> list[str]:
    return ["--interface", str(interface.path), "--prometheus-url", prometheus.url]


def platform(start: Start, interface: Interface, prometheus: FakePrometheus) -> dict[str, Any]:
    with start(REVIEW, *options(interface, prometheus)) as controller:
        controller.wait_until(lambda: "the page can read" in controller.output())
        status, answer = interface.ask("/v1/platform")
    assert status == 200, answer
    return answer


def totals(answer: dict[str, Any]) -> dict[str, int | None]:
    return {number["id"]: number["total"] for number in answer["numbers"]}


NOTHING_KNOWN = {
    "runsWithoutSuccess": None,
    "modelErrors": None,
    "refusals": None,
    "denials": None,
    "secretViolations": None,
    "personalData": None,
    "unreadableRuns": None,
}


def test_it_shows_services_numbers_and_alerts(
    start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    prometheus.samples = [
        *UP[:2],
        ("up", {"job": "amp-rag-agent"}, "0"),
        ("up", {"job": "a-new-one"}, "1"),
        ("amp_microbox_runs_total", {"status": "succeeded"}, "40"),
        ("amp_microbox_runs_total", {"status": "agent_failed"}, "2"),
        ("amp_microbox_runs_total", {"status": "limit_reached"}, "3"),
        ("amp_microbox_runs_total", {"status": "killed"}, "0"),
        ("amp_microbox_denials_total", {"kind": "dns", "destination": "a.example"}, "4"),
        ("amp_microbox_denials_total", {"kind": "dns", "destination": "b.example"}, "1"),
        ("amp_microbox_denials_total", {"kind": "tcp", "destination": "a.example"}, "2"),
        ("amp_microbox_secret_violations_total", {"secret": "KEY", "destination": "x"}, "1"),
        ("amp_pii_detections_total", {"entity_type": "PERSON", "language": "de"}, "5"),
        ("amp_pii_detections_total", {"entity_type": "PERSON", "language": "en"}, "6"),
        ("amp_pii_refusals_total", {"reason": "unauthenticated"}, "1"),
        ("amp_rag_model_call_errors_total", {"status": "529"}, "7"),
        ("amp_exporter_parse_errors_total", {"reason": "schema_version"}, "1"),
    ]
    prometheus.alerts = [
        {
            "labels": {"alertname": "AmpDriftDeniedHosts", "severity": "warning"},
            "annotations": {"summary": "<b>Fewer</b> hosts", "description": "more"},
            "state": "firing",
            "activeAt": "2026-12-27T10:00:00.123456789Z",
            "value": "1e+00",
        }
    ]
    answer = platform(start, interface, prometheus)
    assert (answer["status"], answer["trouble"]) == ("answers", None)
    assert [(one["name"], one["up"]) for one in answer["services"]] == [
        ("amp-pii-service", True),
        ("amp-exporter", True),
        ("amp-rag-agent", False),
        ("a-new-one", True),
    ]
    assert totals(answer) == {
        "runsWithoutSuccess": 5,
        "modelErrors": 7,
        "refusals": 1,
        "denials": 7,
        "secretViolations": 1,
        "personalData": 11,
        "unreadableRuns": 1,
    }
    parts = {number["id"]: number["parts"] for number in answer["numbers"]}
    assert parts["runsWithoutSuccess"] == [
        {"name": "limit_reached", "count": 3},
        {"name": "agent_failed", "count": 2},
    ]
    assert parts["denials"] == [{"name": "dns", "count": 5}, {"name": "tcp", "count": 2}]
    assert answer["alerts"] == [
        {
            "name": "AmpDriftDeniedHosts",
            "severity": "warning",
            "state": "firing",
            "summary": "<b>Fewer</b> hosts",
            "since": "2026-12-27T10:00:00.123456789Z",
        }
    ]
    assert answer["links"] == {
        "grafana": "http://localhost:3001",
        "langfuse": "http://localhost:3000",
    }


def test_a_number_that_is_missing_is_never_0(
    start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    """None is there: AMP has other names for them, and no longer watches two of its services."""
    prometheus.samples, prometheus.counted = UP[:1], {"amp-pii-service": ["amp_pii_new_name"]}
    answer = platform(start, interface, prometheus)
    assert totals(answer) == NOTHING_KNOWN
    assert [one["up"] for one in answer["services"]] == [True, None, None]


def test_0_is_what_a_service_that_is_up_says_it_has_counted(
    start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    """A counter by kind has no sample before its first one. The PII service says that it counts,
    and so does the RAG agent, but that one is down."""
    prometheus.samples = [*UP[:1], ("up", {"job": "amp-rag-agent"}, "0")]
    answer = platform(start, interface, prometheus)
    assert totals(answer) == {**NOTHING_KNOWN, "personalData": 0, "refusals": 0}


@pytest.mark.parametrize("value", ["NaN", "+Inf"])
def test_a_number_that_is_none_takes_no_other_one_along(
    value: str, start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    prometheus.samples += [
        ("amp_pii_refusals_total", {"reason": "x"}, value),
        ("amp_pii_detections_total", {"entity_type": "PERSON"}, "2"),
    ]
    shown = totals(platform(start, interface, prometheus))
    assert (shown["refusals"], shown["personalData"]) == (None, 2)


@pytest.mark.parametrize(
    "instead",
    [(503, "Service Unavailable"), (200, "<html>"), (200, "[]"), (200, '{"data": {"x": 1}}')],
    ids=["refused", "no JSON", "a list", "other fields"],
)
@pytest.mark.parametrize("path", ["/api/v1/alerts", "/api/v1/targets/metadata"])
def test_each_answer_of_prometheus_stands_alone(
    path: str,
    instead: tuple[int, str],
    start: Start,
    interface: Interface,
    prometheus: FakePrometheus,
) -> None:
    prometheus.instead[path] = instead
    answer = platform(start, interface, prometheus)
    assert (answer["status"], answer["alerts"] is None) == ("answers", "alerts" in path)
    assert "AMP's Prometheus answered" in answer["trouble"]
    assert answer["services"][0]["up"] is True


@pytest.mark.parametrize(
    "instead",
    [
        (400, '{"status": "error", "error": "no"}'),
        (200, '{"data": {"result": [{"metric": {}, "value": []}]}}'),
    ],
    ids=["refused", "a sample without a value"],
)
def test_numbers_that_cannot_be_read_leave_the_alerts(
    instead: tuple[int, str], start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    prometheus.instead["/api/v1/query"] = instead
    answer = platform(start, interface, prometheus)
    assert (answer["status"], answer["alerts"]) == ("answers", [])
    assert totals(answer) == NOTHING_KNOWN
    assert [one["up"] for one in answer["services"]] == [None, None, None]


def test_without_monitoring_everything_else_is_there(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    amp.agent = leaves()
    github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
    with start(REVIEW, "--interface", str(interface.path)) as controller:
        controller.wait_until(lambda: any(i["endedAt"] for i in interface.items()))
        nowhere = {"grafana": None, "langfuse": None}
        assert interface.ask("/v1/platform") == (200, {"status": "off", "links": nowhere})
    prometheus.close()
    with start(REVIEW, *options(interface, prometheus)) as controller:
        controller.wait_until(lambda: "the page can read" in controller.output())
        _, answer = interface.ask("/v1/platform")
        assert answer["status"] == "unreachable"
        assert "cannot be reached" in answer["trouble"]
        assert len(interface.items()) == 1


def test_a_link_needs_no_prometheus(start: Start, interface: Interface) -> None:
    address = "https://langfuse.example"
    options = ["--interface", str(interface.path), "--langfuse-url", address]
    with start(REVIEW, *options) as controller:
        controller.wait_until(lambda: "the page can read" in controller.output())
        _, answer = interface.ask("/v1/platform")
    assert answer == {"status": "off", "links": {"grafana": None, "langfuse": address}}


def test_a_prometheus_that_hangs_holds_up_nothing(
    github: FakeGitHub, amp: FakeAmp, start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    amp.agent = leaves()
    goes_on = threading.Event()
    prometheus.before = lambda: goes_on.wait(60)
    first: list[Any] = []
    with start(REVIEW, *options(interface, prometheus)) as controller:
        controller.wait_until(lambda: "the page can read" in controller.output())
        waits = threading.Thread(target=lambda: first.append(interface.ask("/v1/platform")))
        waits.start()
        controller.wait_until(lambda: prometheus.asked)
        # More than the interface takes at once, if each of them had to wait.
        for _ in range(20):
            _, answer = interface.ask("/v1/platform")
            assert answer["status"] == "asking"
        assert len(prometheus.asked) == 1
        pull = github.open_pull({"price.py": "price = 2\n"}, "ready-for-review")
        controller.wait_until(lambda: pull.reviews)
        assert interface.items()
        assert waits.is_alive()
        waits.join(timeout=30)  # it gives up by itself
        goes_on.set()
    ((status, answer),) = first
    assert (status, answer["status"]) == (200, "unreachable")


def test_prometheus_is_asked_once_for_many_looks_and_only_when_somebody_looks(
    start: Start, interface: Interface, prometheus: FakePrometheus
) -> None:
    with start(REVIEW, *options(interface, prometheus)) as controller:
        controller.wait_until(lambda: "the page can read" in controller.output())
        interface.overview()
        assert prometheus.asked == []
        answers = [json.dumps(interface.ask("/v1/platform")) for _ in range(5)]
    assert len(set(answers)) == 1
    assert len(prometheus.asked) == 3


@pytest.mark.parametrize("url", ["http://prometheus.example:9090", "file:///etc/passwd"])
def test_an_address_elsewhere_must_be_encrypted(url: str, start: Start) -> None:
    with start(REVIEW, "--prometheus-url", url) as controller:
        assert controller.process.wait(timeout=30) == 2
