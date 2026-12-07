"""Desktop-owned server. Closing the parent's stdin pipe requests shutdown."""

import asyncio
import socket
import sys
import threading

import uvicorn

from .app import create_app
from .config import HOST


async def serve() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((HOST, 0))
        listener.listen()
        config = uvicorn.Config(
            create_app(), access_log=False, proxy_headers=False, ws="none"
        )
        server = uvicorn.Server(config)

        def watch_parent() -> None:
            sys.stdin.buffer.read(1)
            server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
        print(listener.getsockname()[1], flush=True)
        await server.serve(sockets=[listener])


if __name__ == "__main__":
    asyncio.run(serve())
