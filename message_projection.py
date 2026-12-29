# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Pure text projection of an app-server thread/turns/list response.

The caller requests newest-first turns. This function preserves the received
turn order and each turn's item order; it neither sorts nor infers position.
This is a display-message view, not a complete transcript or provenance proof.
Stable references use the original turn ID and message ID. Message text is
never interpreted as evidence of the speaker's real-world identity.
"""

from copy import deepcopy


def project_messages(data: dict) -> dict:
    """Return user/assistant text, omission counts and unchanged paging cursors.

    Non-text user content is represented by its type, once per omitted element,
    without its payload. Unknown/malformed item types count as omitted items.
    Invalid response/turn/message text containers raise ValueError rather than
    silently inventing empty text or reporting an incomplete view as complete.
    """
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ValueError("invalid_turns_response")
    result = {
        "data": [],
        "coverage": {
            "kind": "display_messages_text_only",
            "full_transcript": False,
            "turn_order": "newest_first_as_received",
            "message_order": "original_items_order",
            "stable_locators": ["turn.id", "message.message_id"],
        },
    }
    for cursor in ("nextCursor", "backwardsCursor"):
        if cursor in data:
            result[cursor] = deepcopy(data[cursor])
    for turn in data["data"]:
        if not isinstance(turn, dict) or not isinstance(turn.get("items"), list):
            raise ValueError("invalid_turn_items")
        projected = {
            key: deepcopy(turn[key])
            for key in ("id", "status", "startedAt", "completedAt")
            if key in turn
        }
        projected["messages"] = []
        projected["omitted_items"] = 0
        for item in turn["items"]:
            if not isinstance(item, dict) or item.get("type") not in ("userMessage", "agentMessage"):
                projected["omitted_items"] += 1
                continue
            message = {}
            if "id" in item:
                message["message_id"] = deepcopy(item["id"])
            if item["type"] == "userMessage":
                if not isinstance(item.get("content"), list):
                    raise ValueError("invalid_user_content")
                message.update(role="user", text_parts=[], omitted_content_types=[])
                for part in item["content"]:
                    if isinstance(part, dict) and part.get("type") == "text":
                        if not isinstance(part.get("text"), str):
                            raise ValueError("invalid_user_text")
                        message["text_parts"].append(part["text"])
                    else:
                        kind = part.get("type") if isinstance(part, dict) else None
                        message["omitted_content_types"].append(
                            kind if isinstance(kind, str) and kind else "unknown"
                        )
            else:
                if not isinstance(item.get("text"), str):
                    raise ValueError("invalid_assistant_text")
                message.update(role="assistant", text=item["text"])
                if "phase" in item:
                    message["phase"] = deepcopy(item["phase"])
            projected["messages"].append(message)
        result["data"].append(projected)
    return result


# Historical reads use the native page position, never the incremental checkpoint.
# Optional strings that look like JSON are otherwise parsed by FastMCP as objects.
import base64
from datetime import datetime, timedelta, timezone

_PAGE = "page-v1:"
_LOCAL = timezone(timedelta(hours=8))


def page_token(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 65536:
        raise ValueError("invalid_page_cursor")
    if value.startswith(_PAGE) or value.lstrip().startswith(("{", "[")) or value.strip() == "null":
        return _PAGE + base64.urlsafe_b64encode(value.encode()).decode("ascii")
    return value


def unpack_page(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 90000:
        raise ValueError("invalid_page_cursor")
    if value.startswith(_PAGE):
        try:
            raw = base64.b64decode(value[len(_PAGE) :], altchars=b"-_", validate=True).decode()
            if not raw or len(raw) > 65536:
                raise ValueError
            return raw
        except (ValueError, UnicodeError) as exc:
            raise ValueError("invalid_page_cursor") from exc
    return value


def expose_page(data):
    result = dict(data)
    for name in ("nextCursor", "backwardsCursor"):
        if name in result:
            result[name] = page_token(result[name])
    return result


def _timestamp(value, *, end=False):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=_LOCAL)
        if end and len(value) == 10:
            dt += timedelta(days=1)
        return dt.timestamp()
    except (ValueError, OverflowError):
        raise ValueError("use ISO date or datetime; default timezone +08:00") from None


async def select_messages(fetch, cursor, limit, query, since, until, anchor, context):
    """Filter projected messages only. Page boundaries never skip unseen matches."""
    start, stop = _timestamp(since), _timestamp(until, end=True)
    if start is not None and stop is not None and stop <= start:
        raise ValueError("invalid_time_range")
    if context and not anchor:
        raise ValueError("context_requires_anchor")
    if anchor and (query or since or until):
        raise ValueError("use_anchor_separately_from_filters")
    if len(query) > 512 or len(anchor) > 256 or (query and not query.strip()):
        raise ValueError("invalid_selector")
    needle = query.casefold()
    scanned = missing = 0
    kept, positions, seen = [], set(), set()
    found = None
    # For an anchor, keep one page of overlap at each scan boundary so that
    # newer neighbours of a match on the next call can still be shown.
    previous = cursor
    for index in range(10 + context):
        if cursor in positions:
            raise ValueError("page_cursor_cycle")
        positions.add(cursor)
        count = 20 if anchor else min(50, limit - len(kept))
        page = project_messages(await fetch(cursor, count))
        turns = page["data"]
        if len(turns) > count:
            raise ValueError("unexpected_upstream_page_size")
        following = page.get("nextCursor")
        if following is not None and (
            not isinstance(following, str) or not following or following in positions
        ):
            raise ValueError("invalid_or_repeated_page_cursor")
        for turn in turns:
            tid = turn.get("id")
            if not tid or tid in seen:
                raise ValueError("invalid_or_repeated_turn")
            seen.add(tid)
            scanned += 1
            if anchor:
                if found is None and (
                    tid == anchor or any(msg.get("message_id") == anchor for msg in turn["messages"])
                ):
                    found = tid
                kept.append(turn)
                if found is None:
                    kept = kept[-context:] if context else []
                elif (
                    len(kept) - 1 - next(i for i, t in enumerate(kept) if t["id"] == found) >= context
                ):
                    break
                continue
            if start is not None or stop is not None:
                ts = turn.get("startedAt")
                if type(ts) not in (int, float):
                    missing += 1
                    continue
                if ts > 10**11:
                    ts /= 1000
                if (start is not None and ts < start) or (stop is not None and ts >= stop):
                    continue
            if needle and not any(
                needle in text.casefold()
                for msg in turn["messages"]
                for text in [msg.get("text", ""), *msg.get("text_parts", [])]
            ):
                continue
            kept.append(turn)
        previous, cursor = cursor, following
        if anchor and found is not None:
            if (
                len(kept) - 1 - next(i for i, t in enumerate(kept) if t["id"] == found) >= context
                or cursor is None
            ):
                cursor = None
                break
        if cursor is None or (not anchor and len(kept) >= limit):
            break
        if index == 9 and anchor and found is None:
            if context and previous is not None:
                cursor = previous
            break
    if anchor and found is None:
        kept = []
    result = {
        "data": kept,
        "nextCursor": page_token(cursor),
        "coverage": page["coverage"],
        "scanned_turns": scanned,
        "has_more": cursor is not None,
        "missing_timestamps": missing,
    }
    if anchor:
        result.update(matched_turn_id=found, context_per_side=context)
    return result
