from app.agents.margin_agent import MarginAgent
from app.agents.pricing_agent import PricingAgent
from app.agents.route_agents import RouteAgent


class QuotationService:
    def __init__(
        self,
        route_agent=None,
        pricing_agent=None,
        margin_agent=None,
    ):
        self.route_agent = (
            route_agent if route_agent is not None else RouteAgent()
        )
        self.pricing_agent = (
            pricing_agent if pricing_agent is not None else PricingAgent()
        )
        self.margin_agent = (
            margin_agent if margin_agent is not None else MarginAgent()
        )

    def price_route(self, route_id, base_freight, containers):
        pricing_result = self.pricing_agent.calculate_pricing(
            route_id=route_id,
            base_freight=base_freight,
        )
        if pricing_result["status"] != "success":
            return pricing_result

        margin_result = self.margin_agent.calculate_margin(
            cost_per_container=pricing_result["demand_adjusted_cost_usd"],
            target_margin_percent=pricing_result["target_margin_percent"],
        )
        if margin_result["status"] != "success":
            return margin_result

        total_cost = pricing_result["demand_adjusted_cost_usd"] * containers
        total_quotation = (
            margin_result["selling_price_per_container_usd"] * containers
        )
        total_profit = total_quotation - total_cost

        return {
            "status": "success",
            "pricing": {
                "base_freight_usd": pricing_result["base_freight_usd"],
                "fuel_surcharge_usd": pricing_result["fuel_surcharge_usd"],
                "port_charge_usd": pricing_result["port_charge_usd"],
                "risk_surcharge_usd": pricing_result["risk_surcharge_usd"],
                "additional_charges_usd": (
                    pricing_result["additional_charges_usd"]
                ),
                "operating_cost_usd": pricing_result["operating_cost_usd"],
                "demand_factor": pricing_result["demand_factor"],
                "demand_adjusted_cost_usd": (
                    pricing_result["demand_adjusted_cost_usd"]
                ),
            },
            "margin": {
                "target_margin_percent": margin_result["target_margin_percent"],
                "selling_price_per_container_usd": (
                    margin_result["selling_price_per_container_usd"]
                ),
                "profit_per_container_usd": (
                    margin_result["profit_per_container_usd"]
                ),
                "actual_margin_percent": margin_result[
                    "actual_margin_percent"
                ],
            },
            "quotation": {
                "total_additional_charges_usd": round(
                    (
                        pricing_result["demand_adjusted_cost_usd"]
                        - pricing_result["base_freight_usd"]
                    )
                    * containers,
                    2,
                ),
                "total_cost_usd": round(total_cost, 2),
                "total_profit_usd": round(total_profit, 2),
                "total_quotation_usd": round(total_quotation, 2),
            },
        }

    def generate_quotation(
        self,
        origin,
        destination,
        cargo_type,
        containers,
    ):
        route_result = self.route_agent.analyze_route(
            origin=origin,
            destination=destination,
            cargo_type=cargo_type,
            containers=containers,
        )
        if route_result["status"] != "success":
            return route_result

        price_result = self.price_route(
            route_id=route_result["recommended_route"],
            base_freight=route_result["base_freight_usd"],
            containers=containers,
        )
        if price_result["status"] != "success":
            return price_result

        return {
            "status": "success",
            "shipment": {
                "origin": origin,
                "destination": destination,
                "cargo_type": cargo_type,
                "containers": containers,
            },
            "route": {
                "recommended_route": route_result["recommended_route"],
                "route_score": route_result["route_score"],
                "transit_time_days": route_result["transit_time_days"],
                "distance_nm": route_result["distance_nm"],
            },
            "pricing": price_result["pricing"],
            "margin": price_result["margin"],
            "quotation": price_result["quotation"],
            "alternatives": route_result["alternatives"],
            "message": "Dynamic quotation generated successfully.",
        }