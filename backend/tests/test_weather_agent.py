import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.agents.weather_agent import WeatherAgent


class WeatherAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = WeatherAgent()

    def test_r001_is_medium(self):
        result = self.agent.assess_weather("R001")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["weather_risk"], "MEDIUM")
        self.assertEqual(result["risk_points"], 7)

    def test_r005_is_low(self):
        result = self.agent.assess_weather("R005")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["weather_risk"], "LOW")

    def test_r002_is_high(self):
        result = self.agent.assess_weather("R002")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["weather_risk"], "HIGH")

    def test_create_update_delete_weather_record(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            csv_path = Path(temporary_directory) / "weather.csv"
            csv_path.write_text(
                "weather_id,route_id,region,wind_speed_knots,wave_height_m,"
                "visibility_km,storm_probability,weather_condition\n"
                "W001,R001,Indian Ocean,28,3.5,12,25,Moderate\n",
                encoding="utf-8",
            )
            agent = WeatherAgent(str(csv_path))

            created = agent.add_weather(
                {
                    "weather_id": "W002",
                    "route_id": "R002",
                    "region": "Indian Ocean",
                    "wind_speed_knots": 35,
                    "wave_height_m": 4.8,
                    "visibility_km": 9,
                    "storm_probability": 40,
                    "weather_condition": "Stormy",
                }
            )
            self.assertEqual(created["weather_risk"], "HIGH")

            updated = agent.update_weather(
                "W002",
                {
                    "route_id": "R002",
                    "region": "Indian Ocean",
                    "wind_speed_knots": 22,
                    "wave_height_m": 2.5,
                    "visibility_km": 15,
                    "storm_probability": 15,
                    "weather_condition": "Good",
                },
            )
            self.assertEqual(updated["weather_risk"], "LOW")
            self.assertTrue(agent.delete_weather("W002"))
            self.assertIsNone(agent.get_weather("W002"))


if __name__ == "__main__":
    unittest.main()
