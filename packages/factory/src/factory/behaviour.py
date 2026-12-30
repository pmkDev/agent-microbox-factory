"""What of a factory a trial has tried (docs/factory-format.md, "Behaviour digest")."""

import hashlib
import json

from factory.rules import Parts, prompt_of
from factory.subset import EXTENSION


def behaviour_digest(parts: Parts) -> str:
    """SHA-256 over what the agents get from an accepted directory. Its limits, paths, repositories
    and what only a person reads are not in it."""
    blueprint = parts.factory["blueprint"]
    default = parts.factory.get("workerDefaults", {}).get("model")
    behaviour = {
        "workers": {
            name: {
                "prompt": worker.body.strip(),
                "model": worker.head.get("model") or default,
                "agent": worker.head[EXTENSION]["agent"],
            }
            for name, worker in parts.workers.items()
        },
        # With the ways between them, whose conditions the foreman reads.
        "start": blueprint["start"]["to"],
        "foreman": blueprint["worker"],
        "stages": {
            name: {
                "prompt": prompt_of(parts, stage),
                "worker": stage["worker"],
                "proof": stage[EXTENSION]["proof"],
                "to": stage["to"],
            }
            for name, stage in blueprint["stages"].items()
        },
        # One that is switched off says nothing to anybody.
        "automations": {
            name: one.body.strip()
            for name, one in parts.automations.items()
            if one.head.get("enabled", True)
        },
        "skills": {
            file: {
                "name": skill.name,
                "text": skill.body.strip(),
                "files": {
                    one.path: [hashlib.sha256(one.content).hexdigest(), one.is_executable]
                    for one in skill.files
                },
            }
            for file, skill in parts.skills.items()
        },
    }
    return hashlib.sha256(json.dumps(behaviour, sort_keys=True).encode()).hexdigest()
