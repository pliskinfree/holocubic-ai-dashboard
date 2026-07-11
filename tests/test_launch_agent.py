import plistlib
import tempfile
import unittest
from pathlib import Path

from holocubic_dashboard.launch_agent import SERVICE_LABEL, install_launch_agent, service_plist_content


class LaunchAgentTests(unittest.TestCase):
    def test_plist_runs_current_python_module_in_aqua_session(self) -> None:
        payload = plistlib.loads(
            service_plist_content(Path("/tmp/venv/bin/python"), Path("/tmp/config.json"), Path("/tmp/runtime")).encode()
        )
        self.assertEqual(payload["Label"], SERVICE_LABEL)
        self.assertIn("holocubic_dashboard", payload["ProgramArguments"])
        self.assertEqual(payload["LimitLoadToSessionType"], "Aqua")
        self.assertNotIn("mirabox", str(payload).lower())

    def test_install_writes_plist_without_launchctl(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            python = root / "python"
            python.write_text("", encoding="utf-8")
            config = root / "config.json"
            config.write_text("{}", encoding="utf-8")
            path = install_launch_agent(
                python,
                config,
                root / "runtime",
                launch_agents_dir=root / "agents",
                use_launchctl=False,
            )
            self.assertTrue(path.is_file())
            self.assertEqual(plistlib.loads(path.read_bytes())["Label"], SERVICE_LABEL)


if __name__ == "__main__":
    unittest.main()
