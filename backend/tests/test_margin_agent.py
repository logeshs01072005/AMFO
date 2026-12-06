import unittest

from app.agents.margin_agent import MarginAgent


class MarginAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = MarginAgent()

    def test_calculates_selling_price_and_actual_margin(self):
        result = self.agent.calculate_margin(800, 20)

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["selling_price_per_container_usd"], 1000)
        self.assertEqual(result["profit_per_container_usd"], 200)
        self.assertEqual(result["actual_margin_percent"], 20)

    def test_rejects_invalid_target_margin(self):
        self.assertEqual(
            self.agent.calculate_margin(800, 100)["status"],
            "error",
        )
        self.assertEqual(
            self.agent.calculate_margin(800, -1)["status"],
            "error",
        )

    def test_rejects_negative_cost(self):
        result = self.agent.calculate_margin(-1, 20)

        self.assertEqual(result["status"], "error")


if __name__ == "__main__":
    unittest.main()
