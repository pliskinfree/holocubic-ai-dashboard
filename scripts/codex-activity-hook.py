#!/usr/bin/env python3
"""Persist a privacy-safe Codex lifecycle snapshot for HoloCubic.

The Codex hook payload may contain prompts, commands, paths, and transcripts.
This program intentionally reads only lifecycle identifiers and never logs or
persists the raw payload.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Mapping


SCHEMA_VERSION = 1
ACTIVE_TTL_SECONDS = 30 * 60
COMPLETE_TTL_SECONDS = 8
ERROR_TTL_SECONDS = 30
MAX_SESSIONS = 32
SUPPORTED_EVENTS = {
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionRequest",
    "Notification",
    "Stop",
    "StopFailure",
}
SUPPORTED_SOURCES = {"claude", "codex"}


def default_activity_file() -> Path:
    return (
        Path.home()
        / "Library"
        / "Application Support"
        / "HoloCubic AI Dashboard"
        / "runtime"
        / "activity.json"
    )


def _hash_identifier(value: Any) -> str:
    text = value if isinstance(value, str) and value else "unknown"
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _project_alias() -> str:
    value = os.environ.get("HOLOCUBIC_ACTIVITY_PROJECT", "")
    return re.sub(r"[^A-Za-z0-9_-]", "", value)[:24]


def _tool_kind(tool_name: Any) -> str:
    name = tool_name if isinstance(tool_name, str) else ""
    if name == "Bash":
        return "shell"
    if name in {"apply_patch", "Edit", "Write", "NotebookEdit"}:
        return "edit"
    if name.startswith("mcp__"):
        return "tool"
    return "other"


def _read_store(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        value = {}
    if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
        return {"schema_version": SCHEMA_VERSION, "revision": 0, "sessions": {}}
    if not isinstance(value.get("sessions"), dict):
        value["sessions"] = {}
    return value


def _write_store(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _prune_sessions(sessions: dict[str, Any], now_epoch: float) -> None:
    expired = []
    for key, session in sessions.items():
        if not isinstance(session, dict) or float(session.get("expires_at_epoch") or 0) <= now_epoch:
            expired.append(key)
    for key in expired:
        sessions.pop(key, None)

    if len(sessions) > MAX_SESSIONS:
        ordered = sorted(
            sessions.items(),
            key=lambda item: float(item[1].get("updated_at_epoch") or 0)
            if isinstance(item[1], dict)
            else 0,
            reverse=True,
        )
        sessions.clear()
        sessions.update(ordered[:MAX_SESSIONS])


def update_activity(
    payload: Mapping[str, Any], activity_file: Path, *, source: str = "codex"
) -> bool:
    event_name = payload.get("hook_event_name")
    if event_name not in SUPPORTED_EVENTS or source not in SUPPORTED_SOURCES:
        return False

    now = datetime.now().astimezone()
    now_epoch = now.timestamp()
    session_key = _hash_identifier(f"{source}:{payload.get('session_id') or 'unknown'}")
    tool_key = _hash_identifier(payload.get("tool_use_id")) if payload.get("tool_use_id") else ""
    lock_file = activity_file.with_suffix(activity_file.suffix + ".lock")
    lock_file.parent.mkdir(parents=True, exist_ok=True)

    with lock_file.open("a+", encoding="utf-8") as lock:
        os.chmod(lock_file, 0o600)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        store = _read_store(activity_file)
        sessions = store["sessions"]
        _prune_sessions(sessions, now_epoch)
        previous = sessions.get(session_key)
        session = dict(previous) if isinstance(previous, dict) else {}
        active_tools = {
            item for item in session.get("active_tools", []) if isinstance(item, str) and item
        }

        state = "thinking"
        event = "prompt"
        tool_kind = ""
        ttl_seconds = ACTIVE_TTL_SECONDS

        if event_name == "PreToolUse":
            state = "working"
            event = "tool_start"
            tool_kind = _tool_kind(payload.get("tool_name"))
            if tool_key:
                active_tools.add(tool_key)
        elif event_name == "PostToolUse":
            if tool_key:
                active_tools.discard(tool_key)
            state = "working" if active_tools else "thinking"
            event = "tool_done"
            tool_kind = _tool_kind(payload.get("tool_name"))
        elif event_name == "PermissionRequest":
            state = "waiting"
            event = "permission"
            tool_kind = _tool_kind(payload.get("tool_name"))
        elif event_name == "Notification":
            notification_type = payload.get("notification_type")
            if notification_type == "idle_prompt":
                # Claude has finished and is waiting for the next user prompt.
                # This is an idle agent, not an alert requiring attention.
                active_tools.clear()
                state = "idle"
                event = "idle"
                ttl_seconds = COMPLETE_TTL_SECONDS
            elif notification_type in {"permission_prompt", "elicitation_dialog"}:
                state = "waiting"
                event = "notification"
            else:
                # Do not let unrelated notifications overwrite a meaningful
                # lifecycle state. The raw notification is never persisted.
                return False
        elif event_name in {"PostToolUseFailure", "StopFailure"}:
            if tool_key:
                active_tools.discard(tool_key)
            state = "error"
            event = "failure"
            tool_kind = _tool_kind(payload.get("tool_name"))
            ttl_seconds = ERROR_TTL_SECONDS
        elif event_name == "Stop":
            active_tools.clear()
            state = "complete"
            event = "stop"
            ttl_seconds = COMPLETE_TTL_SECONDS

        expires = now + timedelta(seconds=ttl_seconds)
        sessions[session_key] = {
            "state": state,
            "source": source,
            "event": event,
            "tool_kind": tool_kind,
            "project": _project_alias(),
            "updated_at": now.isoformat(timespec="seconds"),
            "updated_at_epoch": now_epoch,
            "expires_at": expires.isoformat(timespec="seconds"),
            "expires_at_epoch": expires.timestamp(),
            "active_tools": sorted(active_tools),
        }
        store["revision"] = int(store.get("revision") or 0) + 1
        _write_store(activity_file, store)
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--activity-file", type=Path, default=default_activity_file())
    parser.add_argument("--source", choices=sorted(SUPPORTED_SOURCES), default="codex")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        payload = json.load(sys.stdin)
        if isinstance(payload, Mapping):
            update_activity(payload, args.activity_file.expanduser(), source=args.source)
    except Exception:
        # Observability must never interrupt or slow the Codex agent loop.
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
