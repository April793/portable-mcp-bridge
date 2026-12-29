# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Stateless, source-bound checkpoints for completed visible display turns.

The caller supplies an async newest-first turns/list page fetcher. No state is
acknowledged here: a caller commits progress only by retaining next_cursor.
"""

import base64
import hashlib
import hmac
import json

from message_projection import project_messages

TERMINAL = frozenset(("completed", "interrupted", "failed"))
MAX_PAGES = 20
MAX_TURNS = 2000
MAX_PROJECTED_BYTES = 8 * 1024 * 1024
MAX_BATCH = 2
ORIGIN = "start-of-history-v3"
_DOMAIN = b"upstream-bridge/incremental-visible-turns/v1\0"
_BINDING_KEYS = frozenset(("project", "thread_id", "source_session_tag", "source_key_id"))


def _terminal(turn):
    status = turn.get("status")
    return isinstance(status, str) and status in TERMINAL


def _canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unb64(value):
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if _b64(decoded) != value:
        raise ValueError("invalid_cursor")
    return decoded


def _encode(turn, binding_hash, secret):
    payload = _canonical(
        {"v": 1, "binding": binding_hash, "anchor": turn["id"], "fingerprint": _digest(turn)}
    )
    signature = hmac.new(secret, _DOMAIN + payload, hashlib.sha256).digest()
    return _b64(payload) + "." + _b64(signature)


def _decode(cursor, binding_hash, secret):
    try:
        if not isinstance(cursor, str) or len(cursor) > 16384:
            raise ValueError("invalid_cursor")
        body, signature = cursor.split(".")
        payload = _unb64(body)
        if not hmac.compare_digest(
            _unb64(signature), hmac.new(secret, _DOMAIN + payload, hashlib.sha256).digest()
        ):
            raise ValueError("invalid_cursor")
        value = json.loads(payload)
        if (
            not isinstance(value, dict)
            or set(value) != {"v", "binding", "anchor", "fingerprint"}
            or type(value["v"]) is not int
            or value["v"] != 1
            or not isinstance(value["anchor"], str)
            or not value["anchor"]
            or not isinstance(value["fingerprint"], str)
            or len(value["fingerprint"]) != 64
        ):
            raise ValueError("invalid_cursor")
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError("invalid_cursor") from exc
    if value["binding"] != binding_hash:
        raise ValueError("cursor_binding_mismatch")
    return value


def _validate_turns(turns, turn_ids, message_ids):
    for turn in turns:
        turn_id = turn.get("id")
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("invalid_turn_id")
        if turn_id in turn_ids:
            raise ValueError("duplicate_turn_id")
        turn_ids.add(turn_id)
        for message in turn["messages"]:
            message_id = message.get("message_id")
            if not isinstance(message_id, str) or not message_id:
                raise ValueError("invalid_message_id")
            if message_id in message_ids:
                raise ValueError("duplicate_message_id")
            message_ids.add(message_id)


async def read_incremental(fetch_page, cursor, secret: bytes, binding: dict) -> dict:
    """Return at most two contiguous terminal turns, oldest first.

    Bootstrap reads only the latest page. Later reads search up to MAX_PAGES for
    the signed anchor, failing closed on any ambiguity or change. Edits before
    that anchor are outside coverage. ValueError messages are stable error codes.
    """
    if not isinstance(secret, bytes) or not secret:
        raise ValueError("invalid_cursor_secret")
    if (
        not isinstance(binding, dict)
        or set(binding) != _BINDING_KEYS
        or any(
            not isinstance(binding[k], str) or not binding[k]
            for k in _BINDING_KEYS - {"source_key_id"}
        )
        or (
            binding["source_key_id"] is not None
            and (not isinstance(binding["source_key_id"], str) or not binding["source_key_id"])
        )
    ):
        raise ValueError("invalid_cursor_binding")
    binding_hash = _digest(binding)
    anchor = _decode(cursor, binding_hash, secret) if cursor is not None else None
    origin = anchor is not None and anchor["anchor"] == ORIGIN
    page_cursor = None
    page_cursors, turn_ids, message_ids = set(), set(), set()
    newer = []
    projected_bytes = 0
    found = False
    for _ in range(MAX_PAGES):
        raw = await fetch_page(page_cursor)
        if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
            raise ValueError("invalid_turns_response")
        if len(turn_ids) + len(raw["data"]) > MAX_TURNS:
            raise ValueError("incremental_turn_limit")
        projected = project_messages(raw)
        turns = projected["data"]
        projected_bytes += len(_canonical(turns))
        if projected_bytes > MAX_PROJECTED_BYTES:
            raise ValueError("incremental_scan_limit")
        _validate_turns(turns, turn_ids, message_ids)
        for turn in turns:
            if not origin and anchor is not None and turn["id"] == anchor["anchor"]:
                if not _terminal(turn) or _digest(turn) != anchor["fingerprint"]:
                    raise ValueError("cursor_anchor_changed")
                found = True
                break
            newer.append(turn)
        if anchor is None or found:
            break
        next_page = raw.get("nextCursor")
        if next_page is None and origin:
            break
        if next_page is None:
            raise ValueError("cursor_anchor_missing")
        if not isinstance(next_page, str) or not next_page:
            raise ValueError("invalid_page_cursor")
        if next_page in page_cursors:
            raise ValueError("page_cursor_cycle")
        page_cursors.add(next_page)
        page_cursor = next_page
    else:
        raise ValueError("incremental_scan_limit")

    newer.reverse()
    batch = []
    for turn in newer:
        if not _terminal(turn) or len(batch) == MAX_BATCH:
            break
        batch.append(turn)
    remaining = newer[len(batch) :]
    waiting = bool(remaining and not _terminal(remaining[0]))
    # An empty bootstrap cannot establish any checkpoint yet.
    if anchor is None and not batch:
        waiting = True
    return {
        "data": batch,
        "next_cursor": _encode(batch[-1], binding_hash, secret) if batch else cursor,
        "has_more": bool(remaining) and not waiting,
        "waiting_for_completion": waiting,
        "coverage": {
            "kind": "incremental_completed_visible_turns",
            "full_transcript": False,
            "exactly_once": False,
            "turn_order": "oldest_first",
            "message_order": "original_items_order",
            "checkpoint": "source_bound_stateless_caller_committed",
            "bootstrap": "latest_page_only",
            "history_before_anchor": "outside_coverage",
            "terminal_statuses": sorted(TERMINAL),
        },
    }


async def baseline(fetch, start, secret, binding):
    """Create a real checkpoint even when there are no complete turns yet."""
    if start == "now":
        position = None
        for _ in range(MAX_PAGES):
            page = project_messages(await fetch(position))
            _validate_turns(page["data"], set(), set())
            for turn in page["data"]:
                if _terminal(turn):
                    return _encode(turn, _digest(binding), secret)
            position = page.get("nextCursor")
            if position is None:
                break
        else:
            raise ValueError("incremental_scan_limit")
    elif start != "beginning":
        raise ValueError("choose_start")
    return _encode({"id": ORIGIN}, _digest(binding), secret)


async def follow(db, fetch, args, secret, binding):
    """Commit only an offered checkpoint. An unacknowledged batch can replay."""
    scope = _digest(binding)
    start, ack = args.get("start"), args.get("cursor")
    if start and ack:
        return {"status": "cursor_conflict"}
    db.execute(
        "CREATE TABLE IF NOT EXISTS progress (scope TEXT PRIMARY KEY, current TEXT, offered TEXT)"
    )

    def state():
        return db.execute("SELECT current,offered FROM progress WHERE scope=?", (scope,)).fetchone()

    if not state():
        if start not in ("now", "beginning"):
            return {"status": "choose_start", "choices": ["now", "beginning"], "data": []}
        seed = await baseline(fetch, start, secret, binding)
        with db:
            db.execute("INSERT OR IGNORE INTO progress VALUES(?,?,NULL)", (scope, seed))
    with db:
        db.execute("BEGIN IMMEDIATE")
        current, offered = state()
        if ack and ack != current:
            if ack != offered:
                return {"status": "cursor_conflict"}
            current, offered = ack, None
            db.execute("UPDATE progress SET current=?, offered=NULL WHERE scope=?", (current, scope))
    try:
        result = await read_incremental(fetch, current, secret, binding)
    except ValueError as exc:
        return {"status": "history_check_required", "reason": str(exc), "progress_advanced": False}
    new = result["next_cursor"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if state() != (current, offered):
            return {"status": "cursor_conflict"}
        if offered and new != offered:
            # A later arrival may have filled a formerly partial batch. Never
            # silently replace the cursor that the other call could still confirm.
            for i, turn in enumerate(result["data"]):
                if _encode(turn, scope, secret) == offered:
                    result.update(data=result["data"][: i + 1], has_more=True, next_cursor=offered)
                    break
            else:
                return {"status": "history_check_required", "reason": "pending_batch_changed"}
        elif new != current:
            db.execute("UPDATE progress SET offered=? WHERE scope=?", (new, scope))
    result.update(status="ok", replayed=bool(offered), needs_ack=bool(result["data"]))
    result["coverage"].update(checkpoint="local_acknowledged", bootstrap="explicit_origin")
    return result
