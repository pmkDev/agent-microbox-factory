"""`factory run` as a program, as an operator starts it."""

import os
import signal
import subprocess
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import TracebackType
from typing import Self

_PATIENCE = 30.0


class ControllerProgram:
    """Runs while the `with` block does. Its output can be read at any time."""

    def __init__(
        self, command: list[str], log: Path, environment: Mapping[str, str] | None = None
    ) -> None:
        self._command = command
        self._log = log
        self._environment = environment or {}

    def __enter__(self) -> Self:
        proxies = ("http_proxy", "https_proxy", "all_proxy")
        environment = {k: v for k, v in os.environ.items() if k.lower() not in proxies}
        environment |= self._environment
        with self._log.open("wb") as log:
            self.process = subprocess.Popen(
                self._command, stdout=log, stderr=subprocess.STDOUT, env=environment
            )
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
        self.exit_code = self.process.wait(timeout=_PATIENCE)
        if error is not None:
            print(self.output())

    def output(self) -> str:
        return self._log.read_text()

    def wait_until(self, happened: Callable[[], object], patience: float = _PATIENCE) -> None:
        end = time.monotonic() + patience
        while not happened():
            assert self.process.poll() is None, f"the controller ended:\n{self.output()}"
            assert time.monotonic() < end, f"it did not happen:\n{self.output()}"
            time.sleep(0.02)
