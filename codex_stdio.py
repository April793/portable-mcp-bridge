# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Small client for the public Codex app-server stdio protocol."""

import asyncio
import json
import os
from pathlib import Path


class DesktopSessionClient:
    METHODS = {"thread/list", "thread/read", "thread/turns/list", "thread/queue/list"}

    def __init__(self, codex_command, timeout_seconds=15):
        self.codex_command = codex_command
        self.timeout = timeout_seconds

    async def _start_process(self):
        if not Path(self.codex_command).is_absolute():
            raise ValueError("Use an absolute Codex executable path")
        env = {
            k: os.environ[k]
            for k in ("HOME", "CODEX_HOME", "PATH", "TMPDIR", "LANG", "LC_ALL")
            if k in os.environ
        }
        return await asyncio.create_subprocess_exec(
            self.codex_command,
            "app-server",
            "--listen",
            "stdio://",
            cwd=Path.home(),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024 * 1024,
        )

    async def _stop_process(self, proc):
        if proc.returncode is None:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()

    async def _send(self, proc, msg):
        proc.stdin.write((json.dumps(msg) + "\n").encode())
        await proc.stdin.drain()

    async def _initialize(self, proc):
        await self._exchange(
            proc,
            "initialize",
            {
                "clientInfo": {
                    "name": "portable_mcp_bridge",
                    "title": "Portable MCP Bridge",
                    "version": "3.0.0",
                },
                "capabilities": {"experimentalApi": True},
            },
            0,
        )
        await self._send(proc, {"method": "initialized", "params": {}})

    async def _rpc(self, proc, method, params, request_id):
        if method not in self.METHODS:
            raise ValueError("Method not enabled")
        return await self._exchange(proc, method, params, request_id)

    async def _exchange(self, proc, method, params, request_id):
        async with asyncio.timeout(self.timeout):
            await self._send(proc, {"method": method, "params": params, "id": request_id})
            while True:
                line = await proc.stdout.readline()
                if not line:
                    raise RuntimeError("Codex closed the connection")
                msg = json.loads(line)
                if "method" in msg and "id" in msg:
                    await self._send(
                        proc, {"id": msg["id"], "error": {"code": -32601, "message": "Unsupported"}}
                    )
                    continue
                if msg.get("id") != request_id:
                    continue
                if "error" in msg or not isinstance(msg.get("result"), dict):
                    raise RuntimeError("Codex did not confirm " + method)
                return msg["result"]
