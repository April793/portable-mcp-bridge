# SPDX-License-Identifier: Apache-2.0
"""Connect only to a locally selected, owner-controlled Codex app-server."""

import asyncio
import json
import os
import stat
from pathlib import Path

from codex_stdio import DesktopSessionClient


def check_socket(address):
    path = Path(address)
    if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent:
        raise ValueError("Choose an absolute socket path")
    directory = path.parent.stat()
    if (
        directory.st_uid != os.getuid()
        or directory.st_mode & 0o077
        or path.lstat().st_uid != os.getuid()
    ):
        raise PermissionError("Choose an owner-only socket directory")
    # Codex on macOS uses an owner-only per-user socket and a symlink.
    path = path.resolve(strict=True)
    directory, node = path.parent.stat(), path.lstat()
    if (
        not stat.S_ISSOCK(node.st_mode)
        or directory.st_mode & 0o077
        or directory.st_uid != os.getuid()
        or node.st_uid != os.getuid()
    ):
        raise PermissionError("Expected an owner-only socket directory")
    return str(path)


class Owner(DesktopSessionClient):
    METHODS = {"thread/read", "thread/turns/list", "thread/queue/list", "thread/resume", "turn/start"}

    def __init__(self, command, path):
        super().__init__(command)
        self.path = path

    async def _start_process(self):
        from websockets.asyncio.client import unix_connect

        return await unix_connect(
            check_socket(self.path),
            open_timeout=5,
            close_timeout=2,
            max_size=8 * 1024 * 1024,
            proxy=None,
        )

    async def _stop_process(self, proc):
        await proc.close()

    async def _send(self, proc, msg):
        await proc.send(json.dumps(msg))

    async def _exchange(self, proc, method, params, request_id):
        async with asyncio.timeout(self.timeout):
            await self._send(proc, {"method": method, "params": params, "id": request_id})
            while True:
                msg = json.loads(await proc.recv())
                if "method" in msg:
                    if "id" in msg:
                        await self._send(
                            proc,
                            {"id": msg["id"], "error": {"code": -32601, "message": "Unsupported"}},
                        )
                    continue
                if msg.get("id") != request_id:
                    continue
                if "error" in msg or not isinstance(msg.get("result"), dict):
                    raise RuntimeError("Codex did not confirm " + method)
                return msg["result"]
