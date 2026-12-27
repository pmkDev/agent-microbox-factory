"""The two programs of the image: `page` and `door` (docs/page.md)."""

import argparse
import os
import signal
import threading
from pathlib import Path

from factory_page import door, server

_ENDS = (signal.SIGTERM, signal.SIGINT)


def main() -> None:
    # Blocked in all threads, a signal is kept until the thread below takes it. That holds for the
    # first process of a container too, which would ignore a SIGTERM that is not blocked.
    signal.pthread_sigmask(signal.SIG_BLOCK, _ENDS)
    threading.Thread(target=_end_on_a_signal, daemon=True).start()
    parser = argparse.ArgumentParser(prog="factory_page")
    commands = parser.add_subparsers(dest="command", required=True)
    page = commands.add_parser("page", help="serve the page at a Unix socket")
    page.add_argument("--interface", type=Path, required=True, help="the controller's socket")
    page.add_argument("--socket", type=Path, required=True, help="the socket to make")
    way_in = commands.add_parser("door", help="pass on what comes to a port to a Unix socket")
    way_in.add_argument("--socket", type=Path, required=True, help="the page's socket")
    way_in.add_argument("--port", type=int, default=8090)
    options = parser.parse_args()
    if options.command == "page":
        server.serve(options.socket, options.interface)
    else:
        door.serve(options.port, options.socket)


def _end_on_a_signal() -> None:
    """Ends the program at once, whatever the main thread does.

    A handler would run on the main thread. Python drops what it raises in a destructor, and does
    not run it when the signal arrives just before that thread begins to wait. There is nothing to
    clean up: the next page removes the socket that this one leaves behind.
    """
    signal.sigwait(_ENDS)
    os._exit(0)


if __name__ == "__main__":
    main()
