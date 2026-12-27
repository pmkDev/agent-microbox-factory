"""The two programs of the image: `page` and `door` (docs/page.md)."""

import argparse
import os
import signal
from pathlib import Path
from types import FrameType

from factory_page import door, server


def main() -> None:
    # As the first process of a container, it would ignore SIGTERM without a handler.
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, _end)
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


def _end(_number: int, _frame: FrameType | None) -> None:
    """Ends the program at once, wherever it is.

    It raises nothing, because Python drops an exception that is raised in a destructor. There is
    nothing to clean up either: the next page removes the socket that this one leaves behind.
    """
    os._exit(0)


if __name__ == "__main__":
    main()
