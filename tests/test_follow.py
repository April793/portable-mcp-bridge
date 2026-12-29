# SPDX-License-Identifier: Apache-2.0
import sqlite3
import unittest

from test_incremental_read import turn

from incremental_read import follow


class Progress(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.rows = []
        self.binding = dict(
            project="sample", thread_id="target", source_session_tag="caller", source_key_id="id"
        )

    async def read(self, **args):
        async def fetch(pos):
            offset = int(pos or 0)
            return {
                "data": self.rows[offset : offset + 50],
                "nextCursor": str(offset + 50) if len(self.rows) > offset + 50 else None,
            }

        return await follow(self.db, fetch, args, b"test", self.binding)

    async def test_empty_then_63(self):
        self.assertEqual((await self.read())["status"], "choose_start")
        first = await self.read(start="now")
        self.assertTrue(first["next_cursor"])
        self.rows = [turn(i) for i in range(63, 0, -1)]
        received = []
        for _ in range(33):
            batch = await self.read(cursor=first["next_cursor"])
            received.extend(x["id"] for x in batch["data"])
            first = batch
        self.assertEqual(received, ["t" + str(i) for i in range(1, 64)])
        self.assertEqual((await self.read())["data"], [])

    async def test_start_now_does_not_replay_and_does_not_consume_active(self):
        self.rows = [turn(4, "inProgress"), turn(3), turn(2), turn(1)]
        self.assertEqual((await self.read(start="now"))["data"], [])
        self.rows[0] = turn(4)
        batch = await self.read()
        self.assertEqual(batch["data"][0]["id"], "t4")
        self.rows.insert(0, turn(5))
        self.assertEqual((await self.read())["data"], batch["data"])
        self.assertEqual((await self.read(cursor=batch["next_cursor"]))["data"][0]["id"], "t5")

    async def test_switch(self):
        self.rows = [turn(2), turn(1)]
        batch = await self.read(start="beginning")
        for k in self.binding:
            self.binding[k] += "2"
            self.assertEqual((await self.read(cursor=batch["next_cursor"]))["status"], "choose_start")
            self.assertEqual((await self.read(start="now"))["data"], [])
            self.assertEqual(
                (await self.read(cursor=batch["next_cursor"]))["status"], "cursor_conflict"
            )
            self.binding[k] = self.binding[k][:-1]

    async def test_missing_anchor_is_not_reset(self):
        self.rows = [turn(1)]
        await self.read(start="now")
        self.rows = [turn(2)]
        self.assertEqual((await self.read())["status"], "history_check_required")
