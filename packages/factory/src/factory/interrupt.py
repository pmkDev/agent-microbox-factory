"""Ends the work on a signal wherever it is, also a request that nobody answers.

A signal raises `KeyboardInterrupt`. Python drops an exception that is raised in a destructor, and
its standard library loses one in other places. So the alarm raises it again until it has come
through.
"""

import signal
from types import FrameType

_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGALRM)
# Cleaning up is rarely this slow. When it is, it can leave a scratch folder behind.
_AGAIN_SECONDS = 1.0


def interrupt_on_signals() -> None:
    for number in _SIGNALS:
        signal.signal(number, _interrupt)


def has_come_through() -> None:
    """Does not raise it again. A new signal does."""
    signal.setitimer(signal.ITIMER_REAL, 0)


def ignore_signals() -> None:
    for number in _SIGNALS:
        signal.signal(number, signal.SIG_IGN)


def _interrupt(_number: int, _frame: FrameType | None) -> None:
    signal.setitimer(signal.ITIMER_REAL, _AGAIN_SECONDS)
    raise KeyboardInterrupt
