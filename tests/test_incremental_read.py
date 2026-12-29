# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
import asyncio
import unittest
from copy import deepcopy
from unittest.mock import patch

from incremental_read import read_incremental


def turn(number, status="completed"):
    return {
        "id": f"t{number}",
        "status": status,
        "items": [
            {
                "id": f"u{number}",
                "type": "userMessage",
                "content": [{"type": "text", "text": "original\n完整文本"}, {"type": "image"}],
            },
            {"id": f"a{number}", "type": "agentMessage", "text": "reply"},
            {"type": "toolCall", "payload": "omitted"},
        ],
    }


class IncrementalReadTests(unittest.TestCase):
    def setUp(self):
        self.binding = dict(project="p", thread_id="t", source_session_tag="s", source_key_id="k")
        self.secret = b"test-secret"
        self.calls = []

    def read(self, turns, cursor=None, binding=None, secret=None):
        async def fetch(page):
            self.calls.append(page)
            offset = int(page) if page is not None else 0
            return {
                "data": deepcopy(turns[offset : offset + 2]),
                "nextCursor": str(offset + 2) if offset + 2 < len(turns) else None,
            }

        return asyncio.run(
            read_incremental(fetch, cursor, secret or self.secret, binding or self.binding)
        )

    def seed(self):
        return self.read([turn(2), turn(1)])["next_cursor"]

    def test_bootstrap_projection_and_empty_retry(self):
        result = self.read([turn(2), turn(1), turn(0)])
        self.assertEqual([t["id"] for t in result["data"]], ["t1", "t2"])
        self.assertEqual(self.calls, [None])
        self.assertEqual(result["data"][0]["messages"][0]["text_parts"], ["original\n完整文本"])
        self.assertEqual(result["data"][0]["messages"][0]["omitted_content_types"], ["image"])
        self.assertEqual(result["data"][0]["omitted_items"], 1)
        repeated = self.read([turn(2), turn(1)], result["next_cursor"])
        self.assertEqual(repeated["data"], [])
        self.assertEqual(repeated["next_cursor"], result["next_cursor"])
        self.assertFalse(repeated["has_more"])
        self.assertFalse(repeated["waiting_for_completion"])
        self.assertFalse(result["coverage"]["full_transcript"])

    def test_paginated_anchor_and_backlog_draining_with_retry(self):
        cursor = self.seed()
        turns = [turn(n) for n in range(8, 0, -1)]
        self.calls.clear()
        first = self.read(turns, cursor)
        self.assertEqual(self.calls, [None, "2", "4", "6"])
        self.assertEqual([t["id"] for t in first["data"]], ["t3", "t4"])
        self.assertTrue(first["has_more"])
        self.assertEqual(first, self.read(turns, cursor))
        second = self.read(turns, first["next_cursor"])
        third = self.read(turns, second["next_cursor"])
        self.assertEqual([t["id"] for t in second["data"]], ["t5", "t6"])
        self.assertEqual([t["id"] for t in third["data"]], ["t7", "t8"])
        self.assertFalse(third["has_more"])

    def test_active_then_completed_and_unknown_block(self):
        cursor = self.seed()
        for status in ("inProgress", "unknown", None, [], {}):
            blocked = self.read([turn(4), turn(3, status), turn(2)], cursor)
            self.assertEqual(blocked["data"], [])
            self.assertEqual(blocked["next_cursor"], cursor)
            self.assertTrue(blocked["waiting_for_completion"])
            self.assertFalse(blocked["has_more"])
        completed = self.read([turn(4), turn(3), turn(2)], cursor)
        self.assertEqual([t["id"] for t in completed["data"]], ["t3", "t4"])

    def test_terminal_prefix_before_active(self):
        cursor = self.seed()
        result = self.read([turn(5), turn(4, "inProgress"), turn(3), turn(2)], cursor)
        self.assertEqual([t["id"] for t in result["data"]], ["t3"])
        self.assertTrue(result["waiting_for_completion"])
        self.assertFalse(result["has_more"])

    def test_bootstrap_waiting_and_terminal_variants(self):
        for turns in ([], [turn(1, "inProgress")], [turn(2), turn(1, "inProgress")]):
            result = self.read(turns)
            self.assertEqual(result["data"], [])
            self.assertIsNone(result["next_cursor"])
            self.assertTrue(result["waiting_for_completion"])
        self.assertEqual(len(self.read([turn(2, "failed"), turn(1, "interrupted")])["data"]), 2)
        self.assertIsNotNone(
            self.read([turn(1)], binding={**self.binding, "source_key_id": None})["next_cursor"]
        )

    def test_wrong_binding_secret_and_tamper(self):
        cursor = self.seed()
        for key in self.binding:
            with self.assertRaisesRegex(ValueError, "^cursor_binding_mismatch$"):
                self.read([turn(2)], cursor, {**self.binding, key: "other"})
        with self.assertRaisesRegex(ValueError, "^invalid_cursor$"):
            self.read([turn(2)], cursor, secret=b"changed")
        for broken in ("", cursor + ".", "x" + cursor[1:]):
            with self.assertRaisesRegex(ValueError, "^invalid_cursor$"):
                self.read([turn(2)], broken)

    def test_missing_and_changed_anchor(self):
        cursor = self.seed()
        with self.assertRaisesRegex(ValueError, "^cursor_anchor_missing$"):
            self.read([turn(4), turn(3)], cursor)
        changed = turn(2)
        changed["items"][1]["text"] = "edited"
        for anchor in (changed, turn(2, "inProgress")):
            with self.assertRaisesRegex(ValueError, "^cursor_anchor_changed$"):
                self.read([turn(3), anchor], cursor)

    def test_malformed_and_duplicate_ids(self):
        for bad_id in (None, "", 42):
            malformed = turn(1)
            malformed["id"] = bad_id
            with self.assertRaisesRegex(ValueError, "^invalid_turn_id$"):
                self.read([malformed])
            malformed = turn(1)
            malformed["items"][0]["id"] = bad_id
            with self.assertRaisesRegex(ValueError, "^invalid_message_id$"):
                self.read([malformed])
        with self.assertRaisesRegex(ValueError, "^duplicate_turn_id$"):
            self.read([turn(1), turn(1)])
        duplicate = turn(2)
        duplicate["items"][0]["id"] = "u1"
        with self.assertRaisesRegex(ValueError, "^duplicate_message_id$"):
            self.read([duplicate, turn(1)])
        cursor = self.seed()
        with self.assertRaisesRegex(ValueError, "^duplicate_turn_id$"):
            self.read([turn(5), turn(4), turn(4), turn(2)], cursor)

    def test_page_cycle_and_scan_limit(self):
        cursor = self.seed()
        calls = []

        async def cycle(page):
            calls.append(page)
            return {"data": [turn(100 + len(calls))], "nextCursor": "same"}

        with self.assertRaisesRegex(ValueError, "^page_cursor_cycle$"):
            asyncio.run(read_incremental(cycle, cursor, self.secret, self.binding))

        async def endless(page):
            n = int(page or 100)
            return {"data": [turn(n)], "nextCursor": str(n + 1)}

        with self.assertRaisesRegex(ValueError, "^incremental_scan_limit$"):
            asyncio.run(read_incremental(endless, cursor, self.secret, self.binding))

    def test_projected_bytes_limit_fails_without_truncation(self):
        long_turn = turn(1)
        long_turn["items"][1]["text"] = "long text " * 10000
        self.assertEqual(
            self.read([long_turn])["data"][0]["messages"][1]["text"], long_turn["items"][1]["text"]
        )
        with patch("incremental_read.MAX_PROJECTED_BYTES", 100):
            with self.assertRaisesRegex(ValueError, "^incremental_scan_limit$"):
                self.read([long_turn])
        cursor = self.seed()
        with patch("incremental_read.MAX_PROJECTED_BYTES", 1500):
            with self.assertRaisesRegex(ValueError, "^incremental_scan_limit$"):
                self.read([turn(n) for n in range(8, 0, -1)], cursor)


if __name__ == "__main__":
    unittest.main()
