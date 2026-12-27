import os
import re
import tempfile

import pandas as pd


class RouteAgent:
    REQUIRED_COLUMNS = (
        "route_id",
        "origin",
        "destination",
        "distance_nm",
        "transit_days",
        "transshipments",
        "route_type",
        "base_freight_usd",
    )
    OPTIONAL_COLUMNS = (
        "origin_port",
        "destination_port",
        "carrier",
        "service_frequency",
        "via_ports",
        "container_types",
        "cargo_types",
        "estimated_co2_kg_per_container",
        "schedule_reliability_pct",
        "price_basis",
        "data_status",
    )
    INTEGER_COLUMNS = ("distance_nm", "transit_days", "transshipments")
    LIST_COLUMNS = ("via_ports", "container_types", "cargo_types")
    ROUTE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
    FORMULA_PREFIXES = ("=", "+", "-", "@")

    def __init__(self, dataset_path=None):
        default_dataset_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "data",
            "routes.csv",
        )
        self.dataset_path = dataset_path or default_dataset_path
        self.routes = self._read_routes()
        self._routes_file_signature = self._current_file_signature()

    def _read_routes(self):
        routes = pd.read_csv(
            self.dataset_path,
            dtype={"route_id": str},
        )
        missing_columns = set(self.REQUIRED_COLUMNS).difference(routes.columns)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(f"Routes CSV is missing required columns: {missing}")
        return routes

    def _current_file_signature(self):
        file_stat = os.stat(self.dataset_path)
        return file_stat.st_mtime_ns, file_stat.st_size

    def _reload_if_changed(self):
        if self._current_file_signature() != self._routes_file_signature:
            self.routes = self._read_routes()
            self._routes_file_signature = self._current_file_signature()

    def list_routes(self):
        self._reload_if_changed()
        return [
            self._serialize_route(route)
            for _, route in self.routes.iterrows()
        ]

    def get_route(self, route_id):
        self._reload_if_changed()
        matches = self.routes[self.routes["route_id"] == route_id]
        if matches.empty:
            return None
        return self._serialize_route(matches.iloc[0])

    def add_route(self, route_data):
        self._reload_if_changed()
        self._validate_route(route_data)
        if self.get_route(route_data["route_id"]) is not None:
            raise ValueError("A route with this ID already exists.")

        new_route = {
            column: route_data.get(column)
            for column in self.routes.columns
        }
        updated_routes = pd.concat(
            [self.routes, pd.DataFrame([new_route])],
            ignore_index=True,
        )
        self._save_routes(updated_routes)
        self.routes = updated_routes
        return self.get_route(route_data["route_id"])

    def update_route(self, route_id, route_data):
        self._reload_if_changed()
        if self.get_route(route_id) is None:
            return None
        self._validate_route(route_data, route_id)

        updated_routes = self.routes.copy()
        index = updated_routes.index[updated_routes["route_id"] == route_id][0]
        for column in (
            "origin",
            "destination",
            "distance_nm",
            "transit_days",
            "transshipments",
            "route_type",
            "base_freight_usd",
        ):
            updated_routes.at[index, column] = route_data[column]
        for column in self.OPTIONAL_COLUMNS:
            if column in updated_routes.columns:
                updated_routes.at[index, column] = None

        self._save_routes(updated_routes)
        self.routes = updated_routes
        return self.get_route(route_id)

    def delete_route(self, route_id):
        self._reload_if_changed()
        if self.get_route(route_id) is None:
            return False

        updated_routes = self.routes[self.routes["route_id"] != route_id].copy()
        self._save_routes(updated_routes)
        self.routes = updated_routes.reset_index(drop=True)
        return True

    def analyze_route(
        self,
        origin,
        destination,
        cargo_type,
        containers,
    ):
        self._reload_if_changed()
        matching_routes = self.routes[
            (self.routes["origin"].str.lower() == origin.lower())
            & (self.routes["destination"].str.lower() == destination.lower())
        ].copy()

        if matching_routes.empty:
            return {
                "status": "not_found",
                "message": f"No route found from {origin} to {destination}",
            }

        max_transit = matching_routes["transit_days"].max()
        matching_routes["transit_score"] = 100 - (
            matching_routes["transit_days"] / max_transit * 100
        )

        max_distance = matching_routes["distance_nm"].max()
        matching_routes["distance_score"] = 100 - (
            matching_routes["distance_nm"] / max_distance * 100
        )

        matching_routes["transshipment_score"] = (
            100 - matching_routes["transshipments"] * 20
        )

        matching_routes["route_score"] = (
            matching_routes["transit_score"] * 0.40
            + matching_routes["distance_score"] * 0.25
            + matching_routes["transshipment_score"] * 0.35
        )
        matching_routes = matching_routes.sort_values(
            "route_score",
            ascending=False,
        )

        best_route = matching_routes.iloc[0]
        route_details = self.get_route(best_route["route_id"])
        alternatives = []
        for rank, (_, route) in enumerate(
            matching_routes.iloc[1:].iterrows(),
            start=2,
        ):
            alternatives.append(
                {
                    "rank": rank,
                    "route_id": route["route_id"],
                    "route_type": route["route_type"],
                    "transit_days": int(route["transit_days"]),
                    "distance_nm": int(route["distance_nm"]),
                    "transshipments": int(route["transshipments"]),
                    "route_score": round(float(route["route_score"]), 2),
                    "base_freight_usd": float(route["base_freight_usd"]),
                    "score_breakdown": {
                        "transit_score": round(
                            float(route["transit_score"]),
                            2,
                        ),
                        "distance_score": round(
                            float(route["distance_score"]),
                            2,
                        ),
                        "transshipment_score": round(
                            float(route["transshipment_score"]),
                            2,
                        ),
                    },
                }
            )

        return {
            "status": "success",
            "origin": origin,
            "destination": destination,
            "cargo_type": cargo_type,
            "containers": containers,
            "recommended_route": best_route["route_id"],
            "recommendation_rank": 1,
            "candidate_routes": len(matching_routes),
            "route_type": best_route["route_type"],
            "transit_time_days": int(best_route["transit_days"]),
            "distance_nm": int(best_route["distance_nm"]),
            "transshipments": int(best_route["transshipments"]),
            "route_score": round(float(best_route["route_score"]), 2),
            "score_breakdown": {
                "transit_score": round(float(best_route["transit_score"]), 2),
                "distance_score": round(float(best_route["distance_score"]), 2),
                "transshipment_score": round(
                    float(best_route["transshipment_score"]),
                    2,
                ),
            },
            "base_freight_usd": float(best_route["base_freight_usd"]),
            "estimated_total_freight_usd": round(
                float(best_route["base_freight_usd"]) * containers,
                2,
            ),
            "origin_port": route_details["origin_port"],
            "destination_port": route_details["destination_port"],
            "carrier": route_details["carrier"],
            "via_ports": route_details["via_ports"],
            "service_frequency": route_details["service_frequency"],
            "schedule_reliability_pct": route_details[
                "schedule_reliability_pct"
            ],
            "estimated_co2_kg_per_container": route_details[
                "estimated_co2_kg_per_container"
            ],
            "price_basis": route_details["price_basis"],
            "data_status": route_details["data_status"],
            "alternatives": alternatives,
            "reason": (
                "Route selected using weighted "
                "transit time, distance, and "
                "transshipment analysis."
            ),
        }

    def _validate_route(self, route_data, route_id=None):
        route_id = route_data.get("route_id", route_id)
        if route_id is None or not self.ROUTE_ID_PATTERN.fullmatch(str(route_id)):
            raise ValueError(
                "Route ID may contain only letters, numbers, underscores, and hyphens."
            )

        for column in ("origin", "destination", "route_type"):
            value = route_data.get(column)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{column.replace('_', ' ').capitalize()} is required.")
            if value.lstrip().startswith(self.FORMULA_PREFIXES):
                raise ValueError("Route text cannot begin with a formula character.")

    def _serialize_route(self, route):
        serialized = route.to_dict()
        for column in self.OPTIONAL_COLUMNS:
            value = serialized.get(column)
            if value is None or (
                not isinstance(value, (list, tuple))
                and pd.isna(value)
            ):
                value = [] if column in self.LIST_COLUMNS else None
            elif column in self.LIST_COLUMNS and isinstance(value, str):
                value = [item.strip() for item in value.split(",") if item.strip()]
            serialized[column] = value

        for column in self.INTEGER_COLUMNS:
            serialized[column] = int(serialized[column])
        serialized["base_freight_usd"] = float(serialized["base_freight_usd"])
        return serialized

    def _save_routes(self, routes):
        directory = os.path.dirname(os.path.abspath(self.dataset_path))
        file_descriptor, temporary_path = tempfile.mkstemp(
            dir=directory,
            suffix=".tmp",
        )
        os.close(file_descriptor)
        try:
            routes.to_csv(temporary_path, index=False)
            os.replace(temporary_path, self.dataset_path)
            self._routes_file_signature = self._current_file_signature()
        finally:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)
