"""Ends the work on a signal wherever it is, also a request that nobody answers.

A signal raises `KeyboardInterrupt`. Python drops an exception that is raised in a destructor, and
its standard library loses one in other places. So the alarm raises it again until it has come
through.
"""

import signal
from collections.abc import Generator
from contextlib import contextmanager
from types import FrameType

# SIGHUP: the terminal was closed.
_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGALRM)
# Cleaning up is rarely this slow. When it is, it can leave a scratch folder behind.
_AGAIN_SECONDS = 1.0


@contextmanager
def interrupted_by_signals() -> Generator[None]:
    """What the `with` block does. Once it is interrupted, further signals are ignored."""
    signals = [number for number in _SIGNALS if not _is_ignored_by_nohup(number)]
    before = {number: signal.signal(number, _interrupt) for number in signals}
    try:
        yield
    except KeyboardInterrupt:
        for number in _SIGNALS:
            signal.signal(number, signal.SIG_IGN)
        raise
    stop_raising_again()
    for number, handler in before.items():
        signal.signal(number, handler or signal.SIG_DFL)


def stop_raising_again() -> None:
    """For what must not be cut off once the exception is there. A new signal still raises."""
    signal.setitimer(signal.ITIMER_REAL, 0)


def _is_ignored_by_nohup(number: signal.Signals) -> bool:
    return number == signal.SIGHUP and signal.getsignal(number) == signal.SIG_IGN


def _interrupt(_number: int, _frame: FrameType | None) -> None:
    # It can come twice, from the shell and the kernel, or after a Ctrl-C. Unlike a second Ctrl-C
    # it does not ask to cut anything off.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.setitimer(signal.ITIMER_REAL, _AGAIN_SECONDS)
    raise KeyboardInterrupt
