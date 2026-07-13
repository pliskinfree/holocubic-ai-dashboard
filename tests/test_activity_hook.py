from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).parents[1] / "scripts" / "codex-activity-hook.py"


class CodexActivityHookTests(unittest.TestCase):
    def run_hook(
        self, activity_file: Path, payload: dict, project: str = "", source: str = "codex"
    ) -> dict:
        environment = os.environ.copy()
        environment["HOLOCUBIC_ACTIVITY_PROJECT"] = project
        completed = subprocess.run(
            [
                "/usr/bin/python3",
                str(SCRIPT),
                "--activity-file",
                str(activity_file),
                "--source",
                source,
            ],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            env=environment,
            timeout=5,
            check=False,
        )
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        self.assertEqual(completed.stderr, "")
        return json.loads(activity_file.read_text(encoding="utf-8"))

    def test_persists_only_sanitized_lifecycle_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "activity.json"
            store = self.run_hook(
                path,
                {
                    "hook_event_name": "UserPromptSubmit",
                    "session_id": "private-session-id",
                    "prompt": "secret API_KEY=top-secret",
                    "cwd": "/private/example/SecretClient",
                    "transcript_path": "/private/transcript.jsonl",
                    "model": "gpt-secret",
                },
                project="demo project!",
            )
            text = json.dumps(store)
            for secret in (
                "private-session-id",
                "secret API_KEY",
                "top-secret",
                "/private/example",
                "SecretClient",
                "transcript",
                "gpt-secret",
            ):
                self.assertNotIn(secret, text)
            session = next(iter(store["sessions"].values()))
            self.assertEqual(session["state"], "thinking")
            self.assertEqual(session["source"], "codex")
            self.assertEqual(session["project"], "demoproject")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_maps_tool_permission_and_stop_events(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "activity.json"
            common = {"session_id": "session", "tool_use_id": "tool-1", "tool_name": "Bash"}
            store = self.run_hook(path, {**common, "hook_event_name": "PreToolUse"})
            session = next(iter(store["sessions"].values()))
            self.assertEqual((session["state"], session["event"], session["tool_kind"]), ("working", "tool_start", "shell"))
            store = self.run_hook(path, {**common, "hook_event_name": "PostToolUse"})
            session = next(iter(store["sessions"].values()))
            self.assertEqual(session["state"], "thinking")
            store = self.run_hook(path, {**common, "hook_event_name": "PermissionRequest"})
            session = next(iter(store["sessions"].values()))
            self.assertEqual(session["state"], "waiting")
            store = self.run_hook(path, {**common, "hook_event_name": "Stop"})
            session = next(iter(store["sessions"].values()))
            self.assertEqual(session["state"], "complete")

    def test_keeps_claude_and_codex_sessions_independent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "activity.json"
            self.run_hook(
                path,
                {"hook_event_name": "UserPromptSubmit", "session_id": "same-session"},
                source="codex",
            )
            store = self.run_hook(
                path,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "same-session",
                    "tool_use_id": "tool",
                    "tool_name": "Edit",
                    "tool_input": {"file_path": "/private/secret"},
                },
                source="claude",
            )
            self.assertEqual(len(store["sessions"]), 2)
            by_source = {value["source"]: value for value in store["sessions"].values()}
            self.assertEqual(by_source["codex"]["state"], "thinking")
            self.assertEqual(by_source["claude"]["state"], "working")
            self.assertEqual(by_source["claude"]["tool_kind"], "edit")
            self.assertNotIn("/private/secret", json.dumps(store))

    def test_maps_claude_notification_and_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "activity.json"
            store = self.run_hook(
                path,
                {
                    "hook_event_name": "Notification",
                    "session_id": "claude-session",
                    "notification_type": "permission_prompt",
                    "message": "private notification",
                },
                source="claude",
            )
            session = next(iter(store["sessions"].values()))
            self.assertEqual((session["state"], session["event"]), ("waiting", "notification"))
            store = self.run_hook(
                path,
                {
                    "hook_event_name": "Notification",
                    "session_id": "claude-session",
                    "notification_type": "idle_prompt",
                    "message": "Claude is waiting for your next prompt",
                },
                source="claude",
            )
            session = next(iter(store["sessions"].values()))
            self.assertEqual((session["state"], session["event"]), ("idle", "idle"))
            self.assertEqual(session["active_tools"], [])
            store = self.run_hook(
                path,
                {
                    "hook_event_name": "StopFailure",
                    "session_id": "claude-session",
                    "error": "private provider error",
                },
                source="claude",
            )
            session = next(iter(store["sessions"].values()))
            self.assertEqual((session["state"], session["event"]), ("error", "failure"))
            self.assertNotIn("private", json.dumps(store))

    def test_unrelated_claude_notification_does_not_replace_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "activity.json"
            store = self.run_hook(
                path,
                {"hook_event_name": "UserPromptSubmit", "session_id": "claude-session"},
                source="claude",
            )
            revision = store["revision"]
            store = self.run_hook(
                path,
                {
                    "hook_event_name": "Notification",
                    "session_id": "claude-session",
                    "notification_type": "auth_success",
                    "message": "private account detail",
                },
                source="claude",
            )
            session = next(iter(store["sessions"].values()))
            self.assertEqual(session["state"], "thinking")
            self.assertEqual(store["revision"], revision)
            self.assertNotIn("private", json.dumps(store))

    def test_malformed_or_unknown_input_is_fail_open(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "activity.json"
            for raw in ("not-json", json.dumps({"hook_event_name": "Unknown", "prompt": "secret"})):
                completed = subprocess.run(
                    ["/usr/bin/python3", str(SCRIPT), "--activity-file", str(path)],
                    input=raw,
                    text=True,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(completed.returncode, 0)
                self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
