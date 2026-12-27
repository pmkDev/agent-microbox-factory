"""The `factory` command, as an operator calls it."""

import os
import subprocess
import sys

# For a `sitecustomize.py`. Python drops what is raised in a destructor. The standard library loses
# an exception elsewhere too, for example while it prepares a request.
# Here the signal is lost, and so is the first time that it is raised again.
SIGNAL_IN_A_DESTRUCTOR = """
import os, signal, time
sleep, losses = time.sleep, []
class Dropped:
    def __del__(self):
        if len(losses) == 1:
            os.kill(os.getpid(), signal.{name})
        sleep(5)
def sleep_and_lose_two(seconds):
    if len(losses) < 2:
        losses.append(True)
        Dropped()
    sleep(seconds)
time.sleep = sleep_and_lose_two
"""


def factory(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    command = [sys.executable, "-m", "factory.cli", *arguments]
    return subprocess.run(command, capture_output=True, text=True, check=False, env=environment)
