# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Run only initialize + thread/list against an empty, private Codex home."""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

from codex_stdio import DesktopSessionClient


async def main():
    command = shutil.which(sys.argv[1] if len(sys.argv) > 1 else "codex")
    if not command:
        raise SystemExit("找不到 Codex。请指定可执行文件绝对路径。")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        (root / ".codex").mkdir(mode=0o700)
        os.environ.clear()
        os.environ.update(
            HOME=str(root),
            CODEX_HOME=str(root / ".codex"),
            PATH=str(Path(command).parent) + os.pathsep + os.defpath,
        )
        client = DesktopSessionClient(str(Path(command).absolute()), timeout_seconds=12)
        proc = await client._start_process()
        try:
            await client._initialize(proc)
            result = await client._rpc(
                proc, "thread/list", {"cwd": str(root), "limit": 1, "sortKey": "updated_at"}, 1
            )
            if result.get("data") != []:
                raise SystemExit("空项目返回意外结果，停止。")
        finally:
            await client._stop_process(proc)
    print("PASS · Codex 握手和空项目列窗通过。未读真实会话。")


if __name__ == "__main__":
    asyncio.run(main())
