"""The two programs of the image: `page` and `door` (docs/page.md)."""

import argparse
import signal
from pathlib import Path

from factory_page import door, server


def main() -> None:
    parser = argparse.ArgumentParser(prog="factory_page")
    commands = parser.add_subparsers(dest="command", required=True)
    page = commands.add_parser("page", help="serve the page at a Unix socket")
    page.add_argument("--interface", type=Path, required=True, help="the controller's socket")
    page.add_argument("--socket", type=Path, required=True, help="the socket to make")
    way_in = commands.add_parser("door", help="pass on what comes to a port to a Unix socket")
    way_in.add_argument("--socket", type=Path, required=True, help="the page's socket")
    way_in.add_argument("--port", type=int, default=8090)
    options = parser.parse_args()
    # As the first process of a container, it would ignore SIGTERM without a handler.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        if options.command == "page":
            server.serve(options.socket, options.interface)
        else:
            door.serve(options.port, options.socket)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
