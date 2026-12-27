import tempfile
import unittest
from pathlib import Path

from app.agents.pricing_agent import PricingAgent


class PricingAgentTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.temporary_directory.name) / "pricing.csv"
        self.csv_path.write_text(
            "pricing_id,route_id,fuel_surcharge_usd,port_charge_usd,"
            "demand_factor,risk_surcharge_usd,target_margin_percent\n"
            "P001,R001,100,75,1,50,15\n",
            encoding="utf-8",
        )
        self.agent = PricingAgent(str(self.csv_path))

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_create_update_and_delete_persist_and_change_calculations(self):
        created = self.agent.add_pricing(
            {
                "pricing_id": "P002",
                "route_id": "R002",
                "fuel_surcharge_usd": 120,
                "port_charge_usd": 80,
                "demand_factor": 1.1,
                "risk_surcharge_usd": 40,
                "target_margin_percent": 20,
            }
        )
        self.assertEqual(created["route_id"], "R002")

        updated = self.agent.update_pricing(
            "P002",
            {
                "route_id": "R002",
                "fuel_surcharge_usd": 130,
                "port_charge_usd": 80,
                "demand_factor": 1.1,
                "risk_surcharge_usd": 40,
                "target_margin_percent": 20,
            },
        )
        self.assertEqual(updated["fuel_surcharge_usd"], 130)
        calculation = self.agent.calculate_pricing("R002", 1000)
        self.assertEqual(calculation["status"], "success")
        self.assertEqual(calculation["additional_charges_usd"], 250)
        self.assertEqual(calculation["operating_cost_usd"], 1250)
        self.assertEqual(calculation["demand_adjusted_cost_usd"], 1375)

        reloaded_agent = PricingAgent(str(self.csv_path))
        self.assertEqual(reloaded_agent.get_pricing("P002"), updated)
        self.assertTrue(self.agent.delete_pricing("P002"))
        self.assertIsNone(self.agent.get_pricing("P002"))
        self.assertEqual(
            self.agent.calculate_pricing("R002", 1000)["status"],
            "not_found",
        )

    def test_rejects_duplicate_route_and_invalid_margin(self):
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.agent.add_pricing(
                {
                    "pricing_id": "P002",
                    "route_id": "R001",
                    "fuel_surcharge_usd": 0,
                    "port_charge_usd": 0,
                    "demand_factor": 1,
                    "risk_surcharge_usd": 0,
                    "target_margin_percent": 15,
                }
            )

        with self.assertRaisesRegex(ValueError, "Target margin"):
            self.agent.add_pricing(
                {
                    "pricing_id": "P002",
                    "route_id": "R002",
                    "fuel_surcharge_usd": 0,
                    "port_charge_usd": 0,
                    "demand_factor": 1,
                    "risk_surcharge_usd": 0,
                    "target_margin_percent": 100,
                }
            )

    def test_external_csv_updates_are_picked_up_without_restarting_agent(self):
        self.csv_path.write_text(
            "pricing_id,route_id,fuel_surcharge_usd,port_charge_usd,"
            "demand_factor,risk_surcharge_usd,target_margin_percent\n"
            "P001,R001,200,75,1,50,15\n",
            encoding="utf-8",
        )

        updated = self.agent.calculate_pricing("R001", 1000)

        self.assertEqual(updated["fuel_surcharge_usd"], 200)
        self.assertEqual(updated["operating_cost_usd"], 1325)


if __name__ == "__main__":
    unittest.main()
