"""The rule for `main` (docs/github-app.md): a required check that no job reports blocks every
merge, so each one has to be a job that runs on every pull request."""

import json
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parents[3]


def _jobs_on_every_pull_request() -> set[str]:
    jobs: set[str] = set()
    for file in (ROOT / ".github" / "workflows").glob("*.yml"):
        workflow: dict[Any, Any] = yaml.safe_load(file.read_text())
        # YAML 1.1 reads the key `on` as true. No value means: no filter for paths or branches.
        triggers = workflow[True]
        if "pull_request" in triggers and triggers["pull_request"] is None:
            # A matrix and a called workflow report under other names, such as `python (1)`.
            jobs |= {
                job.get("name", key)
                for key, job in workflow["jobs"].items()
                if not {"if", "strategy", "uses"} & job.keys()
            }
    return jobs


def test_every_required_check_is_a_job_that_runs_on_every_pull_request() -> None:
    rule = json.loads((ROOT / "docs" / "main-rule.json").read_text())
    [checks] = [r["parameters"] for r in rule["rules"] if r["type"] == "required_status_checks"]
    required = {check["context"] for check in checks["required_status_checks"]}

    assert required == {"amp", "container", "python", "zizmor"}
    assert required <= _jobs_on_every_pull_request()
