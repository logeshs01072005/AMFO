import unittest

from app.services.quotation_services import QuotationService


class StubRouteAgent:
    def analyze_route(self, **_kwargs):
        return {
            "status": "success",
            "recommended_route": "R001",
            "route_score": 87.5,
            "transit_time_days": 24,
            "distance_nm": 8650,
            "base_freight_usd": 1850,
            "alternatives": [],
        }


class QuotationServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = QuotationService(route_agent=StubRouteAgent())

    def test_generation_connects_pricing_and_margin_agents(self):
        result = self.service.generate_quotation(
            origin="Chennai",
            destination="Rotterdam",
            cargo_type="General",
            containers=2,
        )

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["route"]["recommended_route"], "R001")
        self.assertEqual(result["pricing"]["operating_cost_usd"], 2075)
        self.assertEqual(result["margin"]["target_margin_percent"], 15)
        self.assertEqual(
            result["margin"]["selling_price_per_container_usd"],
            2441.18,
        )
        self.assertEqual(result["quotation"]["total_quotation_usd"], 4882.36)
        self.assertEqual(result["quotation"]["total_profit_usd"], 732.36)
        self.assertEqual(result["quotation"]["total_cost_usd"], 4150)

    def test_generation_returns_pricing_data_error(self):
        self.service.pricing_agent.calculate_pricing = lambda **_kwargs: {
            "status": "not_found",
            "message": "No pricing data found for route R001",
        }

        result = self.service.generate_quotation(
            origin="Chennai",
            destination="Rotterdam",
            cargo_type="General",
            containers=1,
        )

        self.assertEqual(result["status"], "not_found")
        self.assertEqual(
            result["message"],
            "No pricing data found for route R001",
        )


if __name__ == "__main__":
    unittest.main()
