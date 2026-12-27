"""The way in: passes bytes between a TCP port and the page's Unix socket.

The page has no network, so no port can lead to it. This program has one and looks at nothing of
what it passes on.
"""

import asyncio
from pathlib import Path

# A browser opens about six. More than this are turned away.
_MOST_CONNECTIONS = 64
_CHUNK = 64 * 1024


def serve(port: int, socket: Path) -> None:
    asyncio.run(_serve(port, socket))


async def _serve(port: int, socket: Path) -> None:
    open_now = 0

    async def pass_on(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal open_now
        if open_now >= _MOST_CONNECTIONS:
            writer.close()
            return
        open_now += 1
        try:
            page_reader, page_writer = await asyncio.open_unix_connection(socket)
            try:
                asked = asyncio.create_task(_copy(reader, page_writer))
                # The page says all it has to say and then hangs up.
                await _copy(page_reader, writer)
                asked.cancel()
            finally:
                page_writer.close()
        except OSError:
            pass  # the page is down, or somebody hung up
        finally:
            open_now -= 1
            writer.close()

    # All addresses of its container. Which of the machine's lead here is said in compose.yaml.
    server = await asyncio.start_server(pass_on, "0.0.0.0", port)  # noqa: S104
    async with server:
        await server.serve_forever()


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(_CHUNK):
            writer.write(data)
            await writer.drain()
    except OSError:
        pass
