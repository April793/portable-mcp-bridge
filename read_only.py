# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Small stdio MCP reader for a trusted host. Python stdlib only. No desktop writer."""

import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from codex_stdio import DesktopSessionClient
from message_projection import (
    expose_page,
    project_messages,
    select_messages,
    unpack_page,
)
from source_gate import SourceGate, private_root, settings
from source_probe import SourceProbe

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
STRING = {"type": "string"}
TOOLS = {}


def register(name, desc, required=(), **props):
    TOOLS[name] = {
        "name": name,
        "description": desc,
        "inputSchema": {
            "type": "object",
            "properties": props,
            "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    }


register("bridge_source_probe", "Get a receipt for local operator verification. No chat access.")
register("bridge_projects", "List authorized project labels only.")
register("bridge_tasks", "List exact approved windows.", ("project",), project=STRING)
register(
    "bridge_read",
    "Read visible messages. For older pages pass nextCursor unchanged with same filters.",
    ("project", "thread_id"),
    project=STRING,
    thread_id=STRING,
    query=STRING,
    since=STRING,
    until=STRING,
    cursor=STRING,
    anchor=STRING,
    context={"type": "integer", "minimum": 0, "maximum": 5},
    limit={"type": "integer", "minimum": 1, "maximum": 50},
)


class Reader:
    def __init__(self):
        self.tools = dict(TOOLS)
        self.name = "portable-reader"
        self.root = root = private_root()
        config = settings(root / "projects.json")
        self.projects = config["projects"]
        self.deny = set(config.get("denied_threads", []))
        self.probe = SourceProbe(key_path=root / "session.key")
        self.gate = SourceGate(root / "policy.json", self.projects)
        self.client = DesktopSessionClient(config.get("codex_command", "codex"), timeout_seconds=15)
        self.db = sqlite3.connect(root / "calls.sqlite")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS calls(call_id TEXT PRIMARY KEY,started_at TEXT NOT NULL,"
            "finished_at TEXT,record TEXT NOT NULL)"
        )
        self.initialized = False

    async def dispatch(self, op, args, source):
        return await self.read(op, args, source)

    async def read(self, op, args, source):
        config = settings(self.root / "projects.json")
        if config["codex_command"] != self.client.codex_command:
            raise ValueError("Restart required")
        spec = self.projects[args["project"]]
        if spec != config["projects"].get(args["project"]):
            raise ValueError("Restart required")
        ids = spec["allowed_threads"] if op == "bridge_tasks" else [args["thread_id"]]
        folder = Path(spec["path"]).expanduser().resolve(strict=True)
        if not folder.is_dir() or folder in (Path("/"), Path.home()):
            raise ValueError()
        client = self.client
        if spec.get("owner_socket"):
            from owner import Owner

            client = Owner(self.client.codex_command, spec["owner_socket"])
        proc = await client._start_process()
        try:
            await client._initialize(proc)
            counter = 0

            async def rpc(method, params):
                nonlocal counter
                counter += 1
                return await client._rpc(proc, method, params, counter)

            tasks = []
            for tid in ids:
                if tid in self.deny or tid not in spec["allowed_threads"]:
                    continue
                t = (await rpc("thread/read", {"threadId": tid, "includeTurns": False}))["thread"]
                if t["id"] != tid or Path(t["cwd"]).resolve() != folder:
                    raise ValueError()
                tasks.append({"id": tid, "name": t.get("name")})
            if op == "bridge_tasks":
                return {"tasks": tasks}
            if len(tasks) != 1:
                raise ValueError()

            async def page(position, count):
                return await rpc(
                    "thread/turns/list",
                    dict(
                        threadId=args["thread_id"],
                        limit=count,
                        itemsView="summary",
                        sortDirection="desc",
                        cursor=position,
                    ),
                )

            if op != "bridge_read":
                return await self.extended(op, args, source, rpc, page, t)
            cursor = unpack_page(args.get("cursor"))
            limit = args.get("limit", 2)
            filters = [args.get(k, "") for k in ("query", "since", "until")]
            if any(filters) or args.get("anchor") or args.get("context"):
                return await select_messages(
                    page, cursor, limit, *filters, args.get("anchor", ""), args.get("context", 0)
                )
            return project_messages(expose_page(await page(cursor, limit)))
        finally:
            try:
                await client._stop_process(proc)
            except (OSError, ProcessLookupError, TimeoutError):
                pass

    async def call(self, p):
        op = p["name"]
        schema = self.tools[op]["inputSchema"]
        args = p.get("arguments", {})
        if type(args) != dict or not set(schema["required"]) <= set(args) <= set(
            schema["properties"]
        ):
            raise ValueError()
        for k, v in args.items():
            if k == "context":
                if type(v) != int or not 0 <= v <= 5:
                    raise ValueError()
            elif k == "limit":
                if type(v) != int or not 1 <= v <= 50:
                    raise ValueError()
            elif type(v) != str:
                raise ValueError()
        source = self.probe.observe(p.get("_meta"))
        grant = self.gate.decide(op, source, args)
        if op == "bridge_source_probe":
            rid = str(uuid4())
            stamp = datetime.now(timezone.utc).isoformat()
            item = dict(
                tool=op,
                outcome="returned",
                started_at=stamp,
                source_session_tag=source["session_tag"],
                source_key_id=source["source_key_id"],
            )
            with self.db:
                self.db.execute(
                    "INSERT INTO calls VALUES(?,?,?,?)", (rid, stamp, stamp, json.dumps(item))
                )
            return {"audit_call_id": rid, "session_present": bool(source["session_tag"])}
        if grant is None:
            return {"status": "source_denied"}
        if op == "bridge_projects":
            return {"projects": list(grant)}
        return await self.dispatch(op, args, source)

    async def handle(self, msg):
        method = msg["method"]
        p = msg.get("params", {})
        if method == "initialize":
            v = p.get("protocolVersion")
            self.initialized = True
            return {
                "protocolVersion": v if v in VERSIONS else VERSIONS[0],
                "serverInfo": {"name": self.name, "version": "3.0.0"},
                "capabilities": {"tools": {}},
            }
        if method == "ping":
            return {}
        if not self.initialized:
            raise ValueError()
        if method == "tools/list":
            return {"tools": list(self.tools.values())}
        if method == "tools/call":
            try:
                result = await self.call(p)
                failed = result.get("status") in (
                    "source_denied",
                    "unknown",
                    "conflict",
                    "unavailable",
                    "busy",
                    "unsupported",
                    "history_check_required",
                    "cursor_conflict",
                    "recovery_unverified",
                    "owner_required",
                )
            except Exception:
                result, failed = (
                    {
                        "status": "unavailable",
                        "hint": "Check input, local Codex version and exact window.",
                    },
                    True,
                )
            return {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": failed,
            }
        raise LookupError()


async def main(factory=Reader):
    reader = factory()
    try:
        for line in sys.stdin.buffer:
            out = {"jsonrpc": "2.0", "id": None}
            try:
                msg = json.loads(line)
                if msg.get("jsonrpc") != "2.0":
                    raise ValueError()
                if "id" not in msg:
                    continue
                out["id"] = msg["id"]
                out["result"] = await reader.handle(msg)
            except Exception as exc:
                out["error"] = {
                    "code": -32601 if isinstance(exc, LookupError) else -32600,
                    "message": "Unknown method or invalid request",
                }
            print(json.dumps(out, ensure_ascii=False), flush=True)
    finally:
        reader.db.close()


if __name__ == "__main__":
    asyncio.run(main())
