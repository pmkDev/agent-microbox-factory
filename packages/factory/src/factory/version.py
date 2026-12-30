"""Which controller this is: its package, and the commit that its image was built from."""

import os
import re
from importlib.metadata import version

# The image sets it (packages/factory/Dockerfile), with what whoever built it gave.
_COMMIT = "FACTORY_COMMIT"


def controller_version() -> str:
    """The commit is never guessed. `-dirty` says that the files were not those of the commit."""
    given = os.environ.get(_COMMIT, "")
    commit = given if re.fullmatch(r"[0-9a-f]{40}(-dirty)?", given) else "unknown"
    return f"{version('agent-microbox-factory')} (commit {commit})"
