# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Local-only policy for a trusted host. A new target never inherits a grant."""

import json
import os
import re
from pathlib import Path
from uuid import UUID

READ = {"bridge_tasks", "bridge_read", "bridge_status", "bridge_incremental"}
SEND = {"bridge_continue", "bridge_receipt"}


def private_root():
    os.umask(0o077)
    default = Path.home() / ".local/share/portable-mcp-bridge-v3"
    root = Path(os.environ.get("PORTABLE_BRIDGE_HOME", default)).expanduser()
    if not root.is_absolute() or root.is_symlink():
        raise PermissionError("Use an absolute private directory")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = root.resolve()
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("Private directory required")
    return root


def settings(path):
    if not path.exists():
        return {"projects": {}}
    cfg = json.loads(path.read_text())
    if set(cfg) != {"codex_command", "projects"} or not Path(cfg["codex_command"]).is_absolute():
        raise ValueError("Unexpected configuration")
    for name, spec in cfg["projects"].items():
        folder = Path(spec["path"])
        if (
            not name
            or not folder.is_absolute()
            or folder.resolve() != folder
            or folder in (Path("/"), Path.home())
        ):
            raise ValueError("Use a specific, resolved project directory")
        if set(spec) != {"path", "allowed_threads", "owner_socket"}:
            raise ValueError("Unexpected project options")
        if spec["owner_socket"] is not None and not Path(spec["owner_socket"]).is_absolute():
            raise ValueError("Invalid socket")
        ids = spec["allowed_threads"]
        if not isinstance(ids, list) or len(ids) != 1 or str(UUID(ids[0])) != ids[0]:
            raise ValueError("One exact thread UUID required per alias")
    return cfg


class SourceGate:
    def __init__(self, path, projects):
        self.path, self.projects = path, projects

    def decide(self, tool, source, arguments):
        if tool == "bridge_source_probe":
            return {}
        tag, key = source.get("session_tag"), source.get("source_key_id")
        if not all(type(v) is str and re.fullmatch("[0-9a-f]{32}", v) for v in (tag, key)):
            return None
        try:
            if self.path.is_symlink():
                return None
            scope = {}
            for row in json.loads(self.path.read_text()):
                if row["tag"] != tag or row["key_id"] != key:
                    continue
                project = row["project"]
                if project in scope or row["target"] != self.projects.get(project):
                    return None
                if type(row["send"]) is not bool:
                    return None
                scope[project] = READ | SEND if row["send"] else READ
            if not scope:
                return None
            if tool != "bridge_projects":
                project = arguments.get("project")
                if tool not in scope.get(project, set()):
                    return None
                if (
                    tool != "bridge_tasks"
                    and arguments.get("thread_id") not in self.projects[project]["allowed_threads"]
                ):
                    return None
            return scope
        except (OSError, TypeError, KeyError, ValueError, AttributeError):
            return None
