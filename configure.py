# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Owner-only configuration. Never offered as an MCP tool."""

import argparse
import fcntl
import json
import os
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from source_gate import private_root, settings


def save(path, value):
    tmp = path.with_name(str(uuid4()) + ".tmp")
    with tmp.open("x") as out:
        json.dump(value, out, indent=2, ensure_ascii=False)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("init", "add"):
        cmd = commands.add_parser(name)
        cmd.add_argument("directory", type=Path)
        cmd.add_argument("thread", type=UUID)
        cmd.add_argument("--project", default="demo", required=name == "add")
        cmd.add_argument(
            "--owner-socket",
            type=Path,
            help="Authoritative server for this target, required for send",
        )
        if name == "init":
            cmd.add_argument("--codex", default="codex")
    for name in ("approve-read", "approve-send"):
        cmd = commands.add_parser(name)
        cmd.add_argument("probe", type=UUID)
        cmd.add_argument("--verified", action="store_true", required=True)
        cmd.add_argument("--project", default="demo")
        if name == "approve-send":
            cmd.add_argument("--allow-codex-work", action="store_true", required=True)
    commands.add_parser("revoke").add_argument("--project")
    args = parser.parse_args()
    root = private_root()
    with (root / "config.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        configure(root, args)


def configure(root, args):
    projects, policy = root / "projects.json", root / "policy.json"
    if args.action == "revoke" and not args.project:
        save(policy, [])
        print("All grants revoked for subsequent calls.")
        return
    rows = json.loads(policy.read_text()) if policy.exists() else []
    if args.action == "revoke":
        save(policy, [r for r in rows if r["project"] != args.project])
        print("All grants for this alias revoked.")
        return
    cfg = settings(projects)
    if args.action in ("init", "add"):
        if args.action == "init":
            cmd = shutil.which(args.codex)
            if not cmd or projects.exists() or rows:
                raise SystemExit("Check Codex path or use add for an existing setup.")
            cfg["codex_command"] = str(Path(cmd).absolute())
        folder = args.directory.expanduser().resolve(strict=True)
        if not projects.exists() and args.action == "add":
            raise SystemExit("Run init first.")
        if not folder.is_dir() or folder in (Path("/"), Path.home()):
            raise SystemExit("Use a specific project directory.")
        if (
            not args.project.strip()
            or not args.project.isprintable()
            or len(args.project) > 80
            or args.project in cfg["projects"]
        ):
            raise SystemExit("Use a new short alias.")
        owner = None
        if args.owner_socket:
            from owner import check_socket

            path = args.owner_socket.expanduser()
            path = path.parent.resolve(strict=True) / path.name
            check_socket(path)
            owner = str(path)
        cfg["projects"][args.project] = {
            "path": str(folder),
            "allowed_threads": [str(args.thread)],
            "owner_socket": owner,
        }
        save(projects, cfg)
        print("Target defined. No access granted.")
        return
    spec = cfg["projects"].get(args.project)
    if not spec:
        raise SystemExit("Unknown project alias.")
    with sqlite3.connect((root / "calls.sqlite").as_uri() + "?mode=rw", uri=True) as db:
        db.execute("BEGIN IMMEDIATE")
        record = db.execute(
            "SELECT record FROM calls WHERE call_id=? AND finished_at IS NOT NULL", (str(args.probe),)
        ).fetchone()
        if not record:
            raise SystemExit("No matching unused probe.")
        r = json.loads(record[0])
        age = time.time() - datetime.fromisoformat(r["started_at"]).timestamp()
        if not (
            r["tool"] == "bridge_source_probe"
            and r["outcome"] == "returned"
            and r["source_session_tag"]
            and r["source_key_id"]
            and 0 <= age <= 600
        ):
            raise SystemExit("No recent valid host session.")
        tag, key = r["source_session_tag"], r["source_key_id"]
        matches = [
            v for v in rows if (v["tag"], v["key_id"], v["project"]) == (tag, key, args.project)
        ]
        send = args.action == "approve-send"
        if send and not spec["owner_socket"]:
            raise SystemExit("A shared Codex owner socket is required for send.")
        if send and (len(matches) != 1 or matches[0]["target"] != spec):
            raise SystemExit("Approve read for this exact source and target first.")
        rows = [v for v in rows if v not in matches]
        rows.append(dict(tag=tag, key_id=key, project=args.project, target=spec, send=send))
        db.execute("DELETE FROM calls WHERE call_id=?", (str(args.probe),))
    save(policy, rows)
    print("Read, resume and turn execution granted." if send else "Read only granted.")


if __name__ == "__main__":
    main()
