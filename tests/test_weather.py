import unittest

from holocubic_dashboard.config import WeatherConfig
from holocubic_dashboard.weather import WeatherManager, weather_condition


class WeatherTests(unittest.TestCase):
    def test_weather_condition_labels(self) -> None:
        self.assertEqual(weather_condition(0), "Clear")
        self.assertEqual(weather_condition(63), "Rain")
        self.assertEqual(weather_condition(75), "Snow")
        self.assertEqual(weather_condition(None), "Weather")

    def test_weather_fetch_with_configured_coordinates(self) -> None:
        urls = []

        def opener(url: str, _timeout: float):
            urls.append(url)
            return {
                "current": {
                    "temperature_2m": 24.4,
                    "apparent_temperature": 25.1,
                    "weather_code": 2,
                    "wind_speed_10m": 8.5,
                }
            }

        manager = WeatherManager(
            WeatherConfig(location="Local", latitude=31.23, longitude=121.47),
            opener=opener,
        )

        snapshot = manager.fetch()

        self.assertEqual(snapshot.location, "Local")
        self.assertEqual(snapshot.temperature_c, 24.4)
        self.assertEqual(snapshot.weather_code, 2)
        self.assertEqual(len(urls), 1)
        self.assertIn("api.open-meteo.com", urls[0])

    def test_weather_fetch_geocodes_location(self) -> None:
        def opener(url: str, _timeout: float):
            if "geocoding-api" in url:
                return {
                    "results": [
                        {
                            "name": "Shanghai",
                            "admin1": "Shanghai",
                            "country_code": "CN",
                            "latitude": 31.23,
                            "longitude": 121.47,
                        }
                    ]
                }
            return {
                "current": {
                    "temperature_2m": 29,
                    "apparent_temperature": 31,
                    "weather_code": 0,
                    "wind_speed_10m": 5,
                }
            }

        manager = WeatherManager(WeatherConfig(location="Shanghai"), opener=opener)
        snapshot = manager.fetch()

        self.assertEqual(snapshot.location, "Shanghai, Shanghai, CN")
        self.assertEqual(snapshot.temperature_c, 29)
        self.assertEqual(snapshot.weather_code, 0)


if __name__ == "__main__":
    unittest.main()
