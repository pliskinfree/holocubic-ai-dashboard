import tempfile
import unittest
from pathlib import Path

from holocubic_dashboard.config import load_config, parse_config


class ConfigTests(unittest.TestCase):
    def test_public_example_is_valid(self) -> None:
        config = load_config(Path("mac/config.example.json"))
        self.assertEqual(config.usage.refresh_seconds, 1800)
        self.assertTrue(config.usage.claude_enabled)
        self.assertTrue(config.usage.codex_enabled)
        self.assertFalse(config.usage.gemini_enabled)
        self.assertFalse(config.weather.enabled)
        self.assertEqual(config.server.port, 8788)
        self.assertEqual(config.server.access_token, "")

    def test_rejects_unknown_fields(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown field"):
            parse_config({"server": {"hostname": "localhost"}})

    def test_rejects_invalid_port_and_token_type(self) -> None:
        for server in ({"port": 0}, {"port": 65536}, {"access_token": 123}):
            with self.subTest(server=server), self.assertRaises(ValueError):
                parse_config({"server": server})

    def test_weather_requires_location_or_coordinate_pair(self) -> None:
        with self.assertRaisesRegex(ValueError, "required"):
            parse_config({"weather": {"enabled": True}})
        with self.assertRaisesRegex(ValueError, "configured together"):
            parse_config({"weather": {"latitude": 10}})
        config = parse_config({"weather": {"enabled": True, "latitude": 10, "longitude": 20}})
        self.assertTrue(config.weather.enabled)

    def test_load_errors_do_not_expose_file_contents(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"server":', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "line 1") as error:
                load_config(path)
        self.assertNotIn("access_token", str(error.exception))


if __name__ == "__main__":
    unittest.main()
