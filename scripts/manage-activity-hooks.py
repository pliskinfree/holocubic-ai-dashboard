#!/usr/bin/env python3
"""Install or remove privacy-safe Claude Code and Codex activity hooks."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import tempfile
from typing import Any


CLAUDE_EVENTS: tuple[tuple[str, str | None], ...] = (
    ("UserPromptSubmit", None),
    ("PreToolUse", None),
    ("PostToolUse", None),
    ("PostToolUseFailure", None),
    ("PermissionRequest", None),
    ("Notification", "permission_prompt|idle_prompt|elicitation_dialog"),
    ("Stop", None),
    ("StopFailure", None),
)
CODEX_EVENTS: tuple[tuple[str, str | None], ...] = (
    ("UserPromptSubmit", None),
    ("PreToolUse", None),
    ("PostToolUse", None),
    ("PermissionRequest", None),
    ("Stop", None),
)


def default_activity_file() -> Path:
    return (
        Path.home()
        / "Library"
        / "Application Support"
        / "HoloCubic AI Dashboard"
        / "runtime"
        / "activity.json"
    )


def hook_command(script: Path, activity_file: Path, source: str) -> str:
    parts = [
        "/usr/bin/python3",
        str(script.expanduser().resolve()),
        "--activity-file",
        str(activity_file.expanduser().resolve()),
        "--source",
        source,
    ]
    return " ".join(shlex.quote(part) for part in parts)


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"refusing to modify invalid JSON: {path} "
            f"(line {exc.lineno}, column {exc.colno})"
        ) from exc
    if not isinstance(value, dict):
        raise ValueError(f"refusing to modify non-object JSON: {path}")
    return value


def _write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, previous_mode)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _command_signature(command: Any) -> tuple[str, str, str] | None:
    if not isinstance(command, str):
        return None
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    script = next((part for part in parts if part.endswith("codex-activity-hook.py")), None)
    if script is None or "--activity-file" not in parts:
        return None
    activity_index = parts.index("--activity-file") + 1
    if activity_index >= len(parts):
        return None
    source = "codex"
    if "--source" in parts:
        source_index = parts.index("--source") + 1
        if source_index >= len(parts):
            return None
        source = parts[source_index]

    def normalized_path(value: str) -> str:
        return str(Path(os.path.expandvars(value)).expanduser().resolve())

    return normalized_path(script), normalized_path(parts[activity_index]), source


def _commands_equivalent(candidate: Any, expected: str) -> bool:
    candidate_signature = _command_signature(candidate)
    return candidate_signature is not None and candidate_signature == _command_signature(expected)


def _contains_command(group: Any, command: str) -> bool:
    if not isinstance(group, dict):
        return False
    handlers = group.get("hooks")
    if not isinstance(handlers, list):
        return False
    return any(
        isinstance(handler, dict) and _commands_equivalent(handler.get("command"), command)
        for handler in handlers
    )


def install_hooks(
    path: Path,
    events: tuple[tuple[str, str | None], ...],
    command: str,
) -> bool:
    document = _load(path)
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"hooks must be an object in {path}")
    changed = False
    for event, matcher in events:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"hooks.{event} must be an array in {path}")
        if any(_contains_command(group, command) for group in groups):
            continue
        group: dict[str, Any] = {
            "hooks": [{"type": "command", "command": command, "timeout": 2}]
        }
        if matcher is not None:
            group["matcher"] = matcher
        groups.append(group)
        changed = True
    if changed:
        _write(path, document)
    return changed


def uninstall_hooks(path: Path, command: str) -> bool:
    document = _load(path)
    hooks = document.get("hooks")
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        next_groups = []
        for group in groups:
            if not isinstance(group, dict):
                next_groups.append(group)
                continue
            handlers = group.get("hooks")
            if not isinstance(handlers, list):
                next_groups.append(group)
                continue
            kept = [
                handler
                for handler in handlers
                if not (
                    isinstance(handler, dict)
                    and _commands_equivalent(handler.get("command"), command)
                )
            ]
            if len(kept) != len(handlers):
                changed = True
            if kept:
                copied = dict(group)
                copied["hooks"] = kept
                next_groups.append(copied)
        if next_groups:
            hooks[event] = next_groups
        else:
            hooks.pop(event, None)
    if changed:
        _write(path, document)
    return changed


def installed_count(
    path: Path, events: tuple[tuple[str, str | None], ...], command: str
) -> int:
    document = _load(path)
    hooks = document.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    return sum(
        1
        for event, _matcher in events
        if isinstance(hooks.get(event), list)
        and any(_contains_command(group, command) for group in hooks[event])
    )


def build_parser() -> argparse.ArgumentParser:
    project_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall", "status"))
    parser.add_argument(
        "--hook-script",
        type=Path,
        default=project_dir / "scripts" / "codex-activity-hook.py",
    )
    parser.add_argument("--activity-file", type=Path, default=default_activity_file())
    parser.add_argument(
        "--claude-settings", type=Path, default=Path.home() / ".claude" / "settings.json"
    )
    parser.add_argument(
        "--codex-hooks", type=Path, default=Path.home() / ".codex" / "hooks.json"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.hook_script.is_file():
        raise SystemExit(f"hook script not found: {args.hook_script}")
    targets = (
        ("Claude Code", args.claude_settings, CLAUDE_EVENTS, "claude"),
        ("Codex CLI", args.codex_hooks, CODEX_EVENTS, "codex"),
    )
    try:
        for label, path, events, source in targets:
            command = hook_command(args.hook_script, args.activity_file, source)
            if args.action == "install":
                changed = install_hooks(path, events, command)
                print(f"{label}: {'installed' if changed else 'already installed'} ({path})")
            elif args.action == "uninstall":
                changed = uninstall_hooks(path, command)
                print(f"{label}: {'removed' if changed else 'not installed'} ({path})")
            else:
                count = installed_count(path, events, command)
                print(f"{label}: {count}/{len(events)} hooks installed ({path})")
    except (OSError, ValueError) as exc:
        raise SystemExit(f"error: {exc}") from exc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
