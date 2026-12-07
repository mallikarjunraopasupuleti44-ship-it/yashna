"""Desktop-owned server. Closing the parent's stdin pipe requests shutdown."""

import asyncio
import json
import socket
import sys
import threading

import uvicorn

from .app import create_app
from .auth import DesktopChannelAuth
from .config import HOST


async def serve() -> None:
    auth = DesktopChannelAuth()
    app = create_app(desktop_auth=auth)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((HOST, 0))
        listener.listen()
        config = uvicorn.Config(app, access_log=False, proxy_headers=False, ws="none")
        server = uvicorn.Server(config)

        def watch_parent() -> None:
            while True:
                line = sys.stdin.buffer.readline()
                if not line:
                    server.should_exit = True
                    return
                if not auth.is_active:
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(msg, dict) and msg.get("type") == "desktop_auth":
                        token = msg.get("token")
                        session_id = msg.get("session_id")
                        if isinstance(token, str) and isinstance(session_id, str):
                            try:
                                auth.activate(token, session_id)
                            except ValueError:
                                pass

        threading.Thread(target=watch_parent, daemon=True).start()
        print(listener.getsockname()[1], flush=True)
        await server.serve(sockets=[listener])


if __name__ == "__main__":
    asyncio.run(serve())
