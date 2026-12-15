import os
import re
import tempfile

import pandas as pd


class WeatherAgent:
    REQUIRED_COLUMNS = (
        "weather_id",
        "route_id",
        "region",
        "wind_speed_knots",
        "wave_height_m",
        "visibility_km",
        "storm_probability",
        "weather_condition",
    )
    WEATHER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
    NUMERIC_RANGES = {
        "wind_speed_knots": (0, 1_000_000),
        "wave_height_m": (0, 1_000),
        "visibility_km": (0, 1_000),
        "storm_probability": (0, 100),
    }

    def __init__(self, dataset_path=None):
        default_dataset_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
            "data",
            "weather.csv",
        )
        self.weather_path = dataset_path or default_dataset_path
        self.weather = self._read_weather()
        self._weather_file_signature = self._current_file_signature()

    def _read_weather(self):
        weather = pd.read_csv(
            self.weather_path,
            dtype={"weather_id": str, "route_id": str},
        )
        missing_columns = set(self.REQUIRED_COLUMNS).difference(weather.columns)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(f"Weather CSV is missing required columns: {missing}")
        for column in (
            "wind_speed_knots",
            "wave_height_m",
            "visibility_km",
            "storm_probability",
        ):
            weather[column] = pd.to_numeric(weather[column], errors="raise")
        return weather

    def _current_file_signature(self):
        file_stat = os.stat(self.weather_path)
        return file_stat.st_mtime_ns, file_stat.st_size

    def _reload_if_changed(self):
        if self._current_file_signature() != self._weather_file_signature:
            self.weather = self._read_weather()
            self._weather_file_signature = self._current_file_signature()

    def list_weather(self):
        self._reload_if_changed()
        return [self._serialize_weather(weather) for _, weather in self.weather.iterrows()]

    def get_weather(self, weather_id):
        self._reload_if_changed()
        matches = self.weather[self.weather["weather_id"] == str(weather_id)]
        if matches.empty:
            return None
        return self._serialize_weather(matches.iloc[0])

    def add_weather(self, weather_data):
        self._reload_if_changed()
        self._validate_weather(weather_data)
        if self.get_weather(weather_data["weather_id"]) is not None:
            raise ValueError("A weather record with this ID already exists.")
        if (self.weather["route_id"] == weather_data["route_id"]).any():
            raise ValueError("A weather record already exists for this route.")

        new_weather = {column: weather_data.get(column) for column in self.weather.columns}
        updated_weather = pd.concat(
            [self.weather, pd.DataFrame([new_weather])],
            ignore_index=True,
        )
        self._save_weather(updated_weather)
        self.weather = updated_weather
        return self.get_weather(weather_data["weather_id"])

    def update_weather(self, weather_id, weather_data):
        self._reload_if_changed()
        if self.get_weather(weather_id) is None:
            return None
        self._validate_weather(weather_data, weather_id)
        duplicate_route = (
            (self.weather["route_id"] == weather_data["route_id"])
            & (self.weather["weather_id"] != weather_id)
        ).any()
        if duplicate_route:
            raise ValueError("A weather record already exists for this route.")

        updated_weather = self.weather.copy()
        index = updated_weather.index[
            updated_weather["weather_id"] == str(weather_id)
        ][0]
        for column in self.REQUIRED_COLUMNS:
            if column != "weather_id":
                updated_weather.at[index, column] = weather_data[column]
        self._save_weather(updated_weather)
        self.weather = updated_weather
        return self.get_weather(weather_id)

    def delete_weather(self, weather_id):
        self._reload_if_changed()
        if self.get_weather(weather_id) is None:
            return False
        updated_weather = self.weather[
            self.weather["weather_id"] != str(weather_id)
        ].copy()
        self._save_weather(updated_weather)
        self.weather = updated_weather.reset_index(drop=True)
        return True

    def _validate_weather(self, weather_data, weather_id=None):
        weather_id = weather_data.get("weather_id", weather_id)
        if weather_id is None or not self.WEATHER_ID_PATTERN.fullmatch(str(weather_id)):
            raise ValueError(
                "Weather ID may contain only letters, numbers, underscores, and hyphens."
            )

        route_id = weather_data.get("route_id")
        if not isinstance(route_id, str) or not self.WEATHER_ID_PATTERN.fullmatch(route_id):
            raise ValueError(
                "Route ID may contain only letters, numbers, underscores, and hyphens."
            )

        region = str(weather_data.get("region", "")).strip()
        condition = str(weather_data.get("weather_condition", "")).strip()
        if not region:
            raise ValueError("Region is required.")
        if not condition:
            raise ValueError("Weather condition is required.")

        for column, (minimum, maximum) in self.NUMERIC_RANGES.items():
            try:
                value = float(weather_data[column])
            except (TypeError, ValueError, KeyError) as error:
                raise ValueError(
                    f"{column.replace('_', ' ').capitalize()} must be a number."
                ) from error
            if not pd.notna(value) or value < minimum or value > maximum:
                raise ValueError(
                    f"{column.replace('_', ' ').capitalize()} must be between "
                    f"{minimum} and {maximum}."
                )

    def _serialize_weather(self, weather):
        serialized = weather.to_dict()
        serialized["weather_id"] = str(serialized["weather_id"])
        serialized["route_id"] = str(serialized["route_id"])
        serialized["region"] = str(serialized["region"])
        serialized["weather_condition"] = str(serialized["weather_condition"])
        for column in self.NUMERIC_RANGES:
            serialized[column] = float(serialized[column])
        risk_level, risk_points = self.calculate_risk(
            serialized["wind_speed_knots"],
            serialized["wave_height_m"],
            serialized["visibility_km"],
            serialized["storm_probability"],
        )
        serialized["weather_risk"] = risk_level
        serialized["risk_points"] = risk_points
        return serialized

    def _save_weather(self, weather):
        directory = os.path.dirname(os.path.abspath(self.weather_path))
        file_descriptor, temporary_path = tempfile.mkstemp(
            dir=directory,
            suffix=".tmp",
        )
        os.close(file_descriptor)
        try:
            weather.to_csv(temporary_path, index=False)
            os.replace(temporary_path, self.weather_path)
            self._weather_file_signature = self._current_file_signature()
        finally:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)

    def calculate_risk(
        self,
        wind_speed,
        wave_height,
        visibility,
        storm_probability,
    ):
        risk_points = 0
        if wind_speed >= 35:
            risk_points += 3
        elif wind_speed >= 25:
            risk_points += 2
        else:
            risk_points += 1

        if wave_height >= 4.5:
            risk_points += 3
        elif wave_height >= 3:
            risk_points += 2
        else:
            risk_points += 1

        if visibility < 8:
            risk_points += 3
        elif visibility < 12:
            risk_points += 2
        else:
            risk_points += 1

        if storm_probability >= 40:
            risk_points += 3
        elif storm_probability >= 20:
            risk_points += 2
        else:
            risk_points += 1

        if risk_points >= 10:
            risk_level = "HIGH"
        elif risk_points >= 7:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"
        return risk_level, risk_points

    def assess_weather(self, route_id):
        self._reload_if_changed()
        weather_data = self.weather[
            self.weather["route_id"] == str(route_id)
        ]
        if weather_data.empty:
            return {
                "status": "not_found",
                "message": f"No weather data found for route {route_id}",
            }

        weather = weather_data.iloc[0]
        wind_speed = float(weather["wind_speed_knots"])
        wave_height = float(weather["wave_height_m"])
        visibility = float(weather["visibility_km"])
        storm_probability = float(weather["storm_probability"])
        risk_level, risk_points = self.calculate_risk(
            wind_speed=wind_speed,
            wave_height=wave_height,
            visibility=visibility,
            storm_probability=storm_probability,
        )
        return {
            "status": "success",
            "route_id": str(route_id),
            "region": str(weather["region"]),
            "wind_speed_knots": wind_speed,
            "wave_height_m": wave_height,
            "visibility_km": visibility,
            "storm_probability_percent": storm_probability,
            "weather_condition": str(weather["weather_condition"]),
            "weather_risk": risk_level,
            "risk_points": risk_points,
            "recommendation": (
                "Proceed normally."
                if risk_level == "LOW"
                else (
                    "Monitor weather conditions."
                    if risk_level == "MEDIUM"
                    else "Consider route review and additional risk precautions."
                )
            ),
        }
