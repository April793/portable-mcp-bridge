# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""End-to-end MCP over stdio using only a temporary project and fake app-server."""

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

if importlib.util.find_spec("mcp") is None:
    raise unittest.SkipTest("Optional MCP SDK not installed")

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
from selftest import FAKE


class Portable(unittest.IsolatedAsyncioTestCase):
    async def test_reader(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            for f in ROOT.glob("*.py"):
                shutil.copyfile(f, base / f.name)
            fake = base / "codex"
            (base / "fixture.py").write_text(FAKE)
            fake.write_text(
                "#!/bin/sh\nexec "
                + shlex.quote(sys.executable)
                + " -B -S "
                + shlex.quote(str(base / "fixture.py"))
                + "\n"
            )
            fake.chmod(0o700)
            env = dict(os.environ, PORTABLE_BRIDGE_HOME=str(base / ".local"))

            def configure(*args):
                subprocess.run(
                    [sys.executable, "-B", "configure.py", *args],
                    cwd=base,
                    env=env,
                    check=True,
                    capture_output=True,
                )

            tid = str(uuid.uuid4())
            configure("init", str(base), tid, "--codex", str(fake))
            server = StdioServerParameters(
                env={"PORTABLE_BRIDGE_HOME": env["PORTABLE_BRIDGE_HOME"]},
                command=sys.executable,
                args=["-B", "-S", str(base / "read_only.py")],
            )
            async with stdio_client(server) as (reader, writer):
                async with ClientSession(reader, writer) as client:
                    await client.initialize()

                    async def call(name, args=None, session="fixture-A"):
                        result = await client.call_tool(
                            name, args or {}, meta={"openai/session": session}
                        )
                        return json.loads(result.content[0].text)

                    self.assertEqual((await call("bridge_projects"))["status"], "source_denied")
                    probe = await call("bridge_source_probe")
                    configure(
                        "approve-read",
                        probe.get("source_diagnostics", probe)["audit_call_id"],
                        "--verified",
                    )
                    project = (await call("bridge_projects"))["projects"][0]
                    self.assertEqual(project, "demo")
                    self.assertEqual(
                        (await call("bridge_projects", session="fixture-B"))["status"],
                        "source_denied",
                    )
                    self.assertEqual(
                        (await call("bridge_tasks", {"project": "demo"}))["tasks"][0]["id"], tid
                    )
                    args = {"project": "demo", "thread_id": tid}
                    letters = await call("bridge_read", args)
                    self.assertIn("SYNTHETIC_CANARY", str(letters))
                    bad = {**args, "thread_id": str(uuid.uuid4())}
                    self.assertEqual((await call("bridge_read", bad))["status"], "source_denied")
                    for name in ("bridge_continue", "bridge_steer", "bridge_interrupt"):
                        self.assertEqual((await call(name, args))["status"], "unavailable")
                    configure("revoke")
                    self.assertEqual((await call("bridge_projects"))["status"], "source_denied")
            self.assertNotIn(b"SYNTHETIC_CANARY", (base / ".local/calls.sqlite").read_bytes())
