# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
import json
import unittest
from copy import deepcopy

from message_projection import project_messages


class MessageProjectionTests(unittest.TestCase):
    def test_text_is_exact_without_truncation_joining_or_identity_inference(self):
        long_text = "长文本\n🙂  " * 20000
        short_text = "  我是甲。\n\t"
        data = {
            "data": [
                {
                    "id": "turn-1",
                    "status": "completed",
                    "items": [
                        {
                            "id": "user-1",
                            "type": "userMessage",
                            "content": [
                                {"type": "text", "text": short_text},
                                {"type": "text", "text": ""},
                                {"type": "text", "text": long_text},
                            ],
                        },
                        {
                            "id": "assistant-1",
                            "type": "agentMessage",
                            "text": long_text,
                            "phase": "final_answer",
                        },
                    ],
                }
            ]
        }
        messages = project_messages(data)["data"][0]["messages"]
        self.assertEqual(
            messages[0],
            {
                "message_id": "user-1",
                "role": "user",
                "text_parts": [short_text, "", long_text],
                "omitted_content_types": [],
            },
        )
        self.assertEqual(
            messages[1],
            {
                "message_id": "assistant-1",
                "role": "assistant",
                "text": long_text,
                "phase": "final_answer",
            },
        )

    def test_attachments_tool_and_reasoning_payloads_are_not_returned(self):
        hidden = "PAYLOAD_MUST_NOT_APPEAR"
        data = {
            "data": [
                {
                    "id": "turn-1",
                    "status": "completed",
                    "items": [
                        {"type": "reasoning", "id": "r1", "text": hidden, "summary": [hidden]},
                        {
                            "type": "userMessage",
                            "id": "u1",
                            "content": [
                                {"type": "text", "text": "question", "extra": hidden},
                                {"type": "image", "url": hidden},
                                {"type": "localImage", "path": hidden},
                                {"type": "file", "payload": hidden},
                                {"type": "image", "url": hidden},
                            ],
                        },
                        {"type": "commandExecution", "id": "c1", "aggregatedOutput": hidden},
                        {"type": "mcpToolCall", "id": "m1", "arguments": hidden, "result": hidden},
                        {"type": "agentMessage", "id": "a1", "text": "answer"},
                    ],
                }
            ]
        }
        result = project_messages(data)
        turn = result["data"][0]
        self.assertEqual(turn["omitted_items"], 3)
        self.assertEqual(
            turn["messages"][0]["omitted_content_types"], ["image", "localImage", "file", "image"]
        )
        self.assertEqual([message["message_id"] for message in turn["messages"]], ["u1", "a1"])
        self.assertNotIn(hidden, json.dumps(result))
        self.assertNotIn("phase", turn["messages"][1])

    def test_turn_order_active_status_and_original_timestamp_fields(self):
        data = {
            "data": [
                {"id": "newer", "status": "inProgress", "startedAt": 123, "items": []},
                {"id": "older", "status": "completed", "completedAt": None, "items": []},
            ]
        }
        result = project_messages(data)
        self.assertEqual(
            result["data"],
            [
                {
                    "id": "newer",
                    "status": "inProgress",
                    "startedAt": 123,
                    "messages": [],
                    "omitted_items": 0,
                },
                {
                    "id": "older",
                    "status": "completed",
                    "completedAt": None,
                    "messages": [],
                    "omitted_items": 0,
                },
            ],
        )
        coverage = result["coverage"]
        self.assertEqual(coverage["kind"], "display_messages_text_only")
        self.assertFalse(coverage["full_transcript"])
        self.assertEqual(coverage["turn_order"], "newest_first_as_received")
        self.assertEqual(coverage["message_order"], "original_items_order")
        self.assertEqual(coverage["stable_locators"], ["turn.id", "message.message_id"])

    def test_opaque_pagination_preserved_without_fabricated_fields(self):
        data = {"data": [], "nextCursor": "opaque+/=\n?position=no", "backwardsCursor": None}
        result = project_messages(data)
        self.assertEqual(result["nextCursor"], data["nextCursor"])
        self.assertIsNone(result["backwardsCursor"])
        self.assertEqual(set(result), {"data", "coverage", "nextCursor", "backwardsCursor"})
        without_cursors = project_messages({"data": []})
        self.assertNotIn("nextCursor", without_cursors)
        self.assertNotIn("backwardsCursor", without_cursors)

    def test_input_unchanged_and_result_mutation_does_not_alias_input(self):
        data = {
            "data": [
                {
                    "id": "t1",
                    "status": "completed",
                    "items": [
                        {
                            "id": "u1",
                            "type": "userMessage",
                            "content": [{"type": "text", "text": "original"}],
                        },
                    ],
                }
            ],
            "nextCursor": {"opaque": ["value"]},
        }
        original = deepcopy(data)
        result = project_messages(data)
        self.assertEqual(data, original)
        result["data"][0]["messages"][0]["text_parts"].append("changed")
        result["nextCursor"]["opaque"].append("changed")
        self.assertEqual(data, original)

    def test_unknown_types_report_omissions_without_payload(self):
        data = {
            "data": [
                {
                    "id": "t1",
                    "status": "completed",
                    "items": [
                        {
                            "id": "u1",
                            "type": "userMessage",
                            "content": [
                                {"type": "futureAttachment", "payload": "hidden"},
                                {"payload": "hidden"},
                                None,
                            ],
                        },
                        {"type": "futureItem", "text": "hidden"},
                        {"text": "hidden"},
                        None,
                    ],
                }
            ]
        }
        result = project_messages(data)
        self.assertEqual(result["data"][0]["omitted_items"], 3)
        self.assertEqual(
            result["data"][0]["messages"][0]["omitted_content_types"],
            ["futureAttachment", "unknown", "unknown"],
        )
        self.assertNotIn("hidden", json.dumps(result))

    def test_invalid_containers_fail_instead_of_silently_omitting_text(self):
        for data in (
            {},
            {"data": None},
            {"data": [{}]},
            {"data": [{"items": [{"type": "userMessage", "content": "text"}]}]},
            {"data": [{"items": [{"type": "agentMessage", "text": None}]}]},
            {
                "data": [
                    {"items": [{"type": "userMessage", "content": [{"type": "text", "text": None}]}]}
                ]
            },
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                project_messages(data)


if __name__ == "__main__":
    unittest.main()
