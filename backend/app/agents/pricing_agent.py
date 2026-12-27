import os
import re
import tempfile

import pandas as pd


class PricingAgent:
    REQUIRED_COLUMNS = (
        "pricing_id",
        "route_id",
        "fuel_surcharge_usd",
        "port_charge_usd",
        "demand_factor",
        "risk_surcharge_usd",
        "target_margin_percent",
    )
    PRICING_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
    NUMERIC_RANGES = {
        "fuel_surcharge_usd": (0, 1_000_000_000),
        "port_charge_usd": (0, 1_000_000_000),
        "demand_factor": (0.000001, 100),
        "risk_surcharge_usd": (0, 1_000_000_000),
        "target_margin_percent": (0, 100),
    }

    def __init__(self, dataset_path=None):
        default_dataset_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "pricing.csv",
        )
        self.pricing_path = dataset_path or default_dataset_path
        self.pricing = self._read_pricing()
        self._pricing_file_signature = self._current_file_signature()

    def list_pricing(self):
        self._reload_if_changed()
        return [
            self._serialize_pricing(pricing)
            for _, pricing in self.pricing.iterrows()
        ]

    def get_pricing(self, pricing_id):
        self._reload_if_changed()
        matches = self.pricing[self.pricing["pricing_id"] == pricing_id]
        if matches.empty:
            return None
        return self._serialize_pricing(matches.iloc[0])

    def add_pricing(self, pricing_data):
        self._reload_if_changed()
        self._validate_pricing(pricing_data)
        if self.get_pricing(pricing_data["pricing_id"]) is not None:
            raise ValueError("A pricing record with this ID already exists.")
        if (self.pricing["route_id"] == pricing_data["route_id"]).any():
            raise ValueError("A pricing record already exists for this route.")

        new_pricing = {
            column: pricing_data.get(column)
            for column in self.pricing.columns
        }
        updated_pricing = pd.concat(
            [self.pricing, pd.DataFrame([new_pricing])],
            ignore_index=True,
        )
        self._save_pricing(updated_pricing)
        self.pricing = updated_pricing
        return self.get_pricing(pricing_data["pricing_id"])

    def update_pricing(self, pricing_id, pricing_data):
        self._reload_if_changed()
        if self.get_pricing(pricing_id) is None:
            return None
        self._validate_pricing(pricing_data, pricing_id)
        duplicate_route = (
            (self.pricing["route_id"] == pricing_data["route_id"])
            & (self.pricing["pricing_id"] != pricing_id)
        ).any()
        if duplicate_route:
            raise ValueError("A pricing record already exists for this route.")

        updated_pricing = self.pricing.copy()
        index = updated_pricing.index[
            updated_pricing["pricing_id"] == pricing_id
        ][0]
        for column in self.REQUIRED_COLUMNS:
            if column != "pricing_id":
                updated_pricing.at[index, column] = pricing_data[column]
        self._save_pricing(updated_pricing)
        self.pricing = updated_pricing
        return self.get_pricing(pricing_id)

    def delete_pricing(self, pricing_id):
        self._reload_if_changed()
        if self.get_pricing(pricing_id) is None:
            return False
        updated_pricing = self.pricing[
            self.pricing["pricing_id"] != pricing_id
        ].copy()
        self._save_pricing(updated_pricing)
        self.pricing = updated_pricing.reset_index(drop=True)
        return True

    def _read_pricing(self):
        pricing = pd.read_csv(
            self.pricing_path,
            dtype={"pricing_id": str, "route_id": str},
        )
        missing_columns = set(self.REQUIRED_COLUMNS).difference(pricing.columns)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(f"Pricing CSV is missing required columns: {missing}")
        pricing["pricing_id"] = pricing["pricing_id"].astype(str)
        pricing["route_id"] = pricing["route_id"].astype(str)
        for column in self.NUMERIC_RANGES:
            pricing[column] = pd.to_numeric(pricing[column], errors="raise").astype(
                "float64"
            )
        return pricing

    def _current_file_signature(self):
        file_stat = os.stat(self.pricing_path)
        return file_stat.st_mtime_ns, file_stat.st_size

    def _reload_if_changed(self):
        if self._current_file_signature() != self._pricing_file_signature:
            self.pricing = self._read_pricing()
            self._pricing_file_signature = self._current_file_signature()

    def _validate_pricing(self, pricing_data, pricing_id=None):
        pricing_id = pricing_data.get("pricing_id", pricing_id)
        if (
            pricing_id is None
            or not self.PRICING_ID_PATTERN.fullmatch(str(pricing_id))
        ):
            raise ValueError(
                "Pricing ID may contain only letters, numbers, underscores, and hyphens."
            )

        route_id = pricing_data.get("route_id")
        if (
            not isinstance(route_id, str)
            or not self.PRICING_ID_PATTERN.fullmatch(route_id)
        ):
            raise ValueError(
                "Route ID may contain only letters, numbers, underscores, and hyphens."
            )

        for column, (minimum, maximum) in self.NUMERIC_RANGES.items():
            try:
                value = float(pricing_data[column])
            except (TypeError, ValueError, KeyError) as error:
                raise ValueError(
                    f"{column.replace('_', ' ').capitalize()} must be a number."
                ) from error
            above_maximum = (
                value >= maximum
                if column == "target_margin_percent"
                else value > maximum
            )
            if not pd.notna(value) or value < minimum or above_maximum:
                raise ValueError(
                    f"{column.replace('_', ' ').capitalize()} must be between "
                    f"{minimum} and {maximum}."
                )

    def _serialize_pricing(self, pricing):
        serialized = pricing.to_dict()
        serialized["pricing_id"] = str(serialized["pricing_id"])
        serialized["route_id"] = str(serialized["route_id"])
        for column in self.NUMERIC_RANGES:
            serialized[column] = float(serialized[column])
        return serialized

    def _save_pricing(self, pricing):
        directory = os.path.dirname(os.path.abspath(self.pricing_path))
        file_descriptor, temporary_path = tempfile.mkstemp(
            dir=directory,
            suffix=".tmp",
        )
        os.close(file_descriptor)
        try:
            pricing.to_csv(temporary_path, index=False)
            os.replace(temporary_path, self.pricing_path)
            self._pricing_file_signature = self._current_file_signature()
        finally:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)

    @staticmethod
    def sum_additional_charges(pricing):
        charge_keys = (
            "fuel_surcharge_usd",
            "port_charge_usd",
            "risk_surcharge_usd",
        )
        return round(sum(float(pricing[key]) for key in charge_keys), 2)

    def calculate_pricing(self, route_id, base_freight):
        self._reload_if_changed()
        pricing_data = self.pricing[
            self.pricing["route_id"] == route_id
        ]
        if pricing_data.empty:
            return {
                "status": "not_found",
                "message": f"No pricing data found for route {route_id}",
            }

        pricing = pricing_data.iloc[0]
        fuel_surcharge = float(pricing["fuel_surcharge_usd"])
        port_charge = float(pricing["port_charge_usd"])
        risk_surcharge = float(pricing["risk_surcharge_usd"])
        demand_factor = float(pricing["demand_factor"])
        target_margin = float(pricing["target_margin_percent"])
        operating_cost = (
            base_freight
            + fuel_surcharge
            + port_charge
            + risk_surcharge
        )
        demand_adjusted_cost = operating_cost * demand_factor
        return {
            "status": "success",
            "route_id": route_id,
            "base_freight_usd": base_freight,
            "fuel_surcharge_usd": fuel_surcharge,
            "port_charge_usd": port_charge,
            "risk_surcharge_usd": risk_surcharge,
            "additional_charges_usd": self.sum_additional_charges(pricing),
            "demand_factor": demand_factor,
            "operating_cost_usd": round(operating_cost, 2),
            "demand_adjusted_cost_usd": round(demand_adjusted_cost, 2),
            "target_margin_percent": target_margin,
        }
