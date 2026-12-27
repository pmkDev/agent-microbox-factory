"""The `factory` command, as an operator calls it."""

import os
import subprocess
import sys


def factory(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    command = [sys.executable, "-m", "factory.cli", *arguments]
    return subprocess.run(command, capture_output=True, text=True, check=False, env=environment)
