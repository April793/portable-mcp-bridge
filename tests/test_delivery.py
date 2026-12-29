# SPDX-License-Identifier: Apache-2.0
"""Synthetic transports. Neither external accounts nor real threads are used."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from bridge import Bridge


class Delivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        env = patch.dict(os.environ, PORTABLE_BRIDGE_HOME=str(self.base / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.args = dict(project="a", thread_id=str(uuid4()), text="FIXTURE", request_id=str(uuid4()))
        self.starts = 0
        self.history = []
        self.live = "idle"
        self.mode = "ok"
        self.scope = True
        self.connect()

    def connect(self):
        b = Bridge()
        self.addCleanup(b.db.close)
        self.source = b.probe.observe({"openai/session": "fixture"})
        b.projects = {"a": {"path": str(self.base), "owner_socket": "socket"}}
        b.gate.decide = lambda *a: {"a": {"bridge_continue"}} if self.scope else None

        async def read(op, args, source):
            return await b.extended(
                op, args, source, self.rpc, self.page, {"status": {"type": self.live}}
            )

        b.read = read
        self.b = b

    async def page(self, cursor, count):
        return {"data": self.history[:count]}

    async def rpc(self, method, params):
        if method in ("thread/read", "thread/resume"):
            if method == "thread/resume":
                self.live = "idle"
            if self.mode == "revoked":
                self.scope = False
            return {
                "thread": {
                    "id": "other" if self.mode == "wrong" else params["threadId"],
                    "cwd": str(self.base),
                    "status": {"type": self.live},
                }
            }
        if method == "thread/queue/list":
            if self.mode == "unsupported":
                raise RuntimeError()
            return {"data": [{}] if self.mode == "queued" else []}
        self.assertEqual(method, "turn/start")
        self.starts += 1
        if self.mode == "before":
            raise ConnectionError()
        user = {
            "type": "userMessage",
            "id": "user",
            "clientId": params["clientUserMessageId"],
            "content": params["input"],
        }
        if self.mode == "unrelated":
            user["clientId"] = "other"
        answer = {"type": "agentMessage", "id": "answer", "text": "PONG", "phase": "final_answer"}
        if self.mode == "commentary":
            answer["phase"] = "commentary"
        state = "failed" if self.mode == "failed" else "completed"
        self.history = [dict(id="t", status=state, items=[user, answer])]
        if self.mode in ("after", "unrelated"):
            raise ConnectionError()
        return {"turn": {"id": "t"}}

    async def send(self, **changes):
        return await self.b.dispatch("bridge_continue", {**self.args, **changes}, self.source)

    async def test_resume_replay_restart(self):
        self.live = "notLoaded"
        first = await self.send()
        self.assertTrue(first["resumed"])
        self.assertEqual(first["reply"], "PONG")
        self.connect()
        self.assertEqual((await self.send())["status"], "replied")
        self.assertEqual(self.starts, 1)

    async def test_before_disconnect(self):
        self.mode = "before"
        self.assertEqual((await self.send())["status"], "unknown")
        self.connect()
        self.assertEqual((await self.send())["status"], "unknown")
        self.assertEqual(self.starts, 1)

    async def test_after_disconnect(self):
        self.mode = "after"
        self.assertEqual((await self.send())["status"], "replied")
        self.assertEqual(self.starts, 1)
        self.assertFalse(
            any(b"FIXTURE" in p.read_bytes() for p in (self.base / "state").glob("*.sqlite*"))
        )

    async def test_same_text_is_not_evidence(self):
        self.mode = "unrelated"
        self.assertEqual((await self.send())["status"], "unknown")
        self.assertEqual(self.starts, 1)

    async def test_commentary_only(self):
        self.mode = "commentary"
        self.assertEqual((await self.send())["status"], "completed_without_final")

    async def test_failed_turn(self):
        self.mode = "failed"
        self.assertEqual((await self.send())["status"], "failed")

    async def test_conflict(self):
        await self.send()
        for field in ("thread_id", "project", "text"):
            self.assertEqual((await self.send(**{field: str(uuid4())}))["status"], "conflict")
        self.source = self.b.probe.observe({"openai/session": "another"})
        self.assertEqual((await self.send())["status"], "conflict")
        self.assertEqual(self.starts, 1)

    async def test_gates(self):
        for state, mode in [
            ("active", "ok"),
            ("notLoaded", "wrong"),
            ("unknown", "ok"),
            ("idle", "queued"),
            ("idle", "unsupported"),
            ("idle", "revoked"),
        ]:
            self.live, self.mode = state, mode
            self.assertIn(
                (await self.send())["status"],
                ("busy", "source_denied", "recovery_unverified", "unavailable"),
            )
        self.assertEqual(self.starts, 0)
