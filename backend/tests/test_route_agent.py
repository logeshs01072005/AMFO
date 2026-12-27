import tempfile
import unittest
from pathlib import Path

from app.agents.route_agents import RouteAgent


class RouteAgentTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.temporary_directory.name) / "routes.csv"
        self.csv_path.write_text(
            "route_id,origin,destination,distance_nm,transit_days,"
            "transshipments,route_type,base_freight_usd\n"
            "R001,Chennai,Rotterdam,8650,24,1,Standard,1850\n",
            encoding="utf-8",
        )
        self.agent = RouteAgent(str(self.csv_path))

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_external_csv_updates_are_available_without_restarting_agent(self):
        self.csv_path.write_text(
            "route_id,origin,destination,distance_nm,transit_days,"
            "transshipments,route_type,base_freight_usd\n"
            "R001,Chennai,Rotterdam,8650,24,1,Standard,1850\n"
            "R002,Chennai,Singapore,1840,5,0,Alternative,650\n",
            encoding="utf-8",
        )

        route = self.agent.get_route("R002")

        self.assertIsNotNone(route)
        self.assertEqual(route["destination"], "Singapore")
        self.assertEqual(
            [item["route_id"] for item in self.agent.list_routes()],
            ["R001", "R002"],
        )

        result = self.agent.analyze_route(
            origin="Chennai",
            destination="Singapore",
            cargo_type="General",
            containers=1,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["recommended_route"], "R002")


if __name__ == "__main__":
    unittest.main()
