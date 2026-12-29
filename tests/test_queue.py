# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 2.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Exercise a single delivery intent without contacting a real app-server."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from bridge import Bridge


class Delivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, PORTABLE_BRIDGE_HOME=str(Path(temp.name).resolve()/"state"))
        env.start()
        self.addCleanup(env.stop)
        self.bridge = self.make()
        self.args = dict(thread_id=str(uuid4()), project="test", text="private fixture", request_id=str(uuid4()))
        self.source = self.bridge.probe.observe({"openai/session":"fake"})
        self.count = 0

    def make(self):
        bridge = Bridge()
        self.addCleanup(bridge.db.close)
        return bridge

    async def deliver(self, app="notLoaded", last="completed", pending=False,
                      available=True, ack=True, grant=True):
        async def page(cursor, count):
            return {"data":[{"status":last}]}

        async def rpc(name, params):
            if name == "thread/queue/list":
                if not available:
                    raise RuntimeError()
                return {"data":[{}] if pending else []}
            self.assertEqual(name,"thread/queue/add")
            self.count += 1
            await asyncio.sleep(0)
            return {"queuedSubmission":{"id":"receipt","clientUserMessageId":
                                        params["clientUserMessageId"] if ack else "mismatch"}}

        with patch.object(self.bridge.gate, "decide", return_value={"test":{"bridge_continue"}} if grant else None):
            return await self.bridge.extended("bridge_continue", self.args, self.source, rpc, page,
                                              {"status":{"type":app}})

    async def test_unsafe_or_unknown_preflight(self):
        for kw in (dict(app="active"),dict(last="inProgress"),dict(pending=True),dict(app="unknown"),
                   dict(available=False),dict(grant=False)):
            self.assertIn((await self.deliver(**kw))["status"], ("busy","unsupported","source_denied","unavailable"))
        self.assertEqual(self.count,0)

    async def test_restart(self):
        sent = await self.deliver()
        self.bridge = self.make()
        self.assertEqual(await self.deliver(),sent)
        self.assertEqual(self.count,1)

    async def test_mismatched_ack(self):
        with self.assertRaises(ValueError):
            await self.deliver(ack=False)
        self.assertEqual((await self.deliver())["status"], "unknown")
        self.assertEqual(self.count,1)

    async def test_same_key_cannot_change_intent(self):
        await self.deliver()
        for field in ("thread_id","project","text"):
            args = {**self.args,field:str(uuid4())}
            self.assertEqual(self.bridge.lookup(args,self.source)[0]["status"],"conflict")
        other = self.bridge.probe.observe({"openai/session":"other"})
        self.assertEqual(self.bridge.lookup(self.args,other)[0]["status"],"conflict")
        self.assertEqual(self.count,1)
