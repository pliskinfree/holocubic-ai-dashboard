from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).parents[1] / "scripts" / "manage-activity-hooks.py"
HOOK_SCRIPT = Path(__file__).parents[1] / "scripts" / "codex-activity-hook.py"


class ManageActivityHooksTests(unittest.TestCase):
    def run_manager(self, directory: Path, action: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "/usr/bin/python3",
                str(SCRIPT),
                action,
                "--hook-script",
                str(HOOK_SCRIPT),
                "--activity-file",
                str(directory / "runtime" / "activity.json"),
                "--claude-settings",
                str(directory / "claude.json"),
                "--codex-hooks",
                str(directory / "codex.json"),
            ],
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )

    def test_install_is_idempotent_and_preserves_existing_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            custom = {
                "theme": "dark",
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "Bash", "hooks": [{"type": "command", "command": "custom-hook"}]}
                    ]
                },
            }
            (directory / "claude.json").write_text(json.dumps(custom), encoding="utf-8")
            first = self.run_manager(directory, "install")
            second = self.run_manager(directory, "install")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            claude = json.loads((directory / "claude.json").read_text(encoding="utf-8"))
            codex = json.loads((directory / "codex.json").read_text(encoding="utf-8"))
            self.assertEqual(claude["theme"], "dark")
            self.assertIn("custom-hook", json.dumps(claude))
            self.assertEqual(len(claude["hooks"]["Notification"]), 1)
            self.assertEqual(
                claude["hooks"]["Notification"][0]["matcher"],
                "permission_prompt|idle_prompt|elicitation_dialog",
            )
            self.assertEqual(len(codex["hooks"]["Stop"]), 1)
            self.assertIn("already installed", second.stdout)

    def test_uninstall_removes_only_managed_commands(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            self.assertEqual(self.run_manager(directory, "install").returncode, 0)
            document = json.loads((directory / "claude.json").read_text(encoding="utf-8"))
            document["hooks"]["Stop"].append(
                {"hooks": [{"type": "command", "command": "keep-me"}]}
            )
            (directory / "claude.json").write_text(json.dumps(document), encoding="utf-8")
            result = self.run_manager(directory, "uninstall")
            self.assertEqual(result.returncode, 0, result.stderr)
            claude = json.loads((directory / "claude.json").read_text(encoding="utf-8"))
            self.assertIn("keep-me", json.dumps(claude))
            self.assertNotIn("codex-activity-hook.py", json.dumps(claude))
            codex = json.loads((directory / "codex.json").read_text(encoding="utf-8"))
            self.assertNotIn("codex-activity-hook.py", json.dumps(codex))

    def test_install_recognizes_legacy_equivalent_command(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            activity = directory / "runtime" / "activity.json"
            legacy = (
                f'/usr/bin/python3 "{HOOK_SCRIPT.resolve()}" '
                f'--activity-file "{activity.resolve()}"'
            )
            document = {
                "hooks": {
                    "Stop": [
                        {"hooks": [{"type": "command", "command": legacy, "timeout": 2}]}
                    ]
                }
            }
            (directory / "codex.json").write_text(json.dumps(document), encoding="utf-8")
            result = self.run_manager(directory, "install")
            self.assertEqual(result.returncode, 0, result.stderr)
            codex = json.loads((directory / "codex.json").read_text(encoding="utf-8"))
            self.assertEqual(len(codex["hooks"]["Stop"]), 1)
            removed = self.run_manager(directory, "uninstall")
            self.assertEqual(removed.returncode, 0, removed.stderr)
            codex = json.loads((directory / "codex.json").read_text(encoding="utf-8"))
            self.assertNotIn("Stop", codex.get("hooks", {}))

    def test_invalid_existing_json_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            path = directory / "claude.json"
            path.write_text("{invalid", encoding="utf-8")
            result = self.run_manager(directory, "install")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_text(encoding="utf-8"), "{invalid")


if __name__ == "__main__":
    unittest.main()
