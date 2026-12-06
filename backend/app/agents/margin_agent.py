class MarginAgent:
    def calculate_margin(
        self,
        cost_per_container,
        target_margin_percent,
    ):
        if cost_per_container < 0:
            return {
                "status": "error",
                "message": "Cost per container must be non-negative.",
            }

        target_margin = target_margin_percent / 100
        if target_margin < 0 or target_margin >= 1:
            return {
                "status": "error",
                "message": "Margin percentage must be between 0 and below 100.",
            }

        selling_price = (
            cost_per_container
            / (1 - target_margin)
        )
        profit = (
            selling_price
            - cost_per_container
        )
        actual_margin = (
            (profit / selling_price) * 100
            if selling_price
            else 0
        )

        return {
            "status": "success",
            "cost_per_container_usd": round(
                cost_per_container,
                2,
            ),
            "target_margin_percent": round(
                target_margin_percent,
                2,
            ),
            "selling_price_per_container_usd": round(
                selling_price,
                2,
            ),
            "profit_per_container_usd": round(
                profit,
                2,
            ),
            "actual_margin_percent": round(
                actual_margin,
                2,
            ),
            "message": (
                "Selling price calculated "
                "using target margin."
            ),
        }
