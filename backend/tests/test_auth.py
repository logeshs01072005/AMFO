import hashlib
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from fastapi.testclient import TestClient


_test_directory = tempfile.TemporaryDirectory()
os.environ["AUTH_DB_PATH"] = str(Path(_test_directory.name) / "users.sqlite3")
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "a-secure-test-password-2026"
os.environ["SESSION_SECRET"] = "test-session-secret-with-at-least-32-characters"
os.environ["COOKIE_SECURE"] = "false"

from app import auth
import main


def post_with_captcha(client, path, payload):
    challenge = client.get("/api/auth/captcha").json()
    match = re.fullmatch(
        r"What is (\d+) ([+-]) (\d+)\?",
        challenge["question"],
    )
    left, operator, right = match.groups()
    left, right = int(left), int(right)
    answer = left + right if operator == "+" else left - right
    return client.post(
        path,
        json={
            **payload,
            "captcha_challenge_id": challenge["challenge_id"],
            "captcha_answer": str(answer),
        },
    )


class AuthenticationTests(unittest.TestCase):
    def test_password_reset_email_uses_configured_smtp_sender(self):
        with patch.dict(
            os.environ,
            {
                "SMTP_HOST": "smtp.example.com",
                "SMTP_PORT": "587",
                "SMTP_USERNAME": "sender@example.com",
                "SMTP_PASSWORD": "test-password",
                "SMTP_FROM_EMAIL": "AMFO <sender@example.com>",
                "SMTP_USE_SSL": "false",
            },
        ):
            with patch("main.smtplib.SMTP") as smtp_class:
                main._send_password_reset_email("customer@example.com", "123456")

        smtp_class.assert_called_once_with("smtp.example.com", 587, timeout=10)
        smtp = smtp_class.return_value.__enter__.return_value
        smtp.starttls.assert_called_once_with()
        smtp.login.assert_called_once_with("sender@example.com", "test-password")
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["From"], "AMFO <sender@example.com>")
        self.assertEqual(message["To"], "customer@example.com")
        self.assertIn("123456", message.get_content())

    def remove_pricing_for_route(self, route_id):
        agent = main.pricing_agent
        original_pricing = agent.pricing
        agent.pricing = agent.pricing[
            agent.pricing["route_id"] != route_id
        ].copy()
        self.addCleanup(setattr, agent, "pricing", original_pricing)

    def test_captcha_is_required_and_single_use_after_attempt(self):
        with TestClient(main.app) as client:
            challenge = client.get("/api/auth/captcha").json()
            match = re.fullmatch(
                r"What is (\d+) ([+-]) (\d+)\?",
                challenge["question"],
            )
            left, operator, right = match.groups()
            left, right = int(left), int(right)
            answer = left + right if operator == "+" else left - right
            payload = {
                "email": "admin@example.com",
                "password": "a-secure-test-password-2026",
                "captcha_challenge_id": challenge["challenge_id"],
            }

            missing_captcha = client.post(
                "/api/auth/login",
                json={"email": payload["email"], "password": payload["password"]},
            )
            self.assertEqual(missing_captcha.status_code, 422)

            incorrect_answer = client.post(
                "/api/auth/login",
                json={**payload, "captcha_answer": "incorrect"},
            )
            self.assertEqual(incorrect_answer.status_code, 400)

            reused_challenge = client.post(
                "/api/auth/login",
                json={**payload, "captcha_answer": str(answer)},
            )
            self.assertEqual(reused_challenge.status_code, 400)

    def test_existing_quotation_table_gets_shipment_fields(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / "existing.sqlite3"
            connection = sqlite3.connect(database_path)
            try:
                connection.execute(
                    """
                    CREATE TABLE quotations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_by INTEGER NOT NULL,
                        customer_name TEXT NOT NULL,
                        route_id TEXT NOT NULL,
                        cargo_type TEXT NOT NULL,
                        containers INTEGER NOT NULL,
                        status TEXT NOT NULL DEFAULT 'Pending',
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            finally:
                connection.close()

            with patch.object(auth, "DATABASE_PATH", database_path):
                auth.initialize_auth_database()

            connection = sqlite3.connect(database_path)
            try:
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(quotations)")
                }
            finally:
                connection.close()
            self.assertIn("shipment_status", columns)
            self.assertIn("shipment_status_updated_at", columns)
            with patch.object(auth, "DATABASE_PATH", database_path):
                with auth.database_connection() as connection:
                    user_columns = {
                        row["name"]
                        for row in connection.execute("PRAGMA table_info(users)")
                    }
            self.assertTrue(
                {
                    "organization",
                    "designation",
                    "phone",
                    "country",
                    "state",
                    "address",
                    "pincode",
                    "pronouns",
                }.issubset(user_columns)
            )


    def test_admin_can_manage_csv_routes_and_existing_quotes_protect_routes(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            csv_path = Path(temporary_directory) / "routes.csv"
            csv_path.write_text(
                "route_id,origin,destination,distance_nm,transit_days,"
                "transshipments,route_type,base_freight_usd,carrier\n"
                "R001,Chennai,Rotterdam,8650,24,1,Standard,1850,Example Line\n",
                encoding="utf-8",
            )
            agent = main.RouteAgent(str(csv_path))
            with patch.object(main, "route_agent", agent):
                with TestClient(main.app) as client:
                    self.assertEqual(
                        client.post(
                            "/api/admin/routes",
                            json={
                                "route_id": "R900",
                                "origin": "Mundra",
                                "destination": "Singapore",
                                "distance_nm": 2800,
                                "transit_days": 9,
                                "transshipments": 1,
                                "route_type": "Standard",
                                "base_freight_usd": 920,
                            },
                        ).status_code,
                        401,
                    )
                    login = post_with_captcha(
                        client,
                        "/api/auth/login",
                        {
                            "email": "admin@example.com",
                            "password": "a-secure-test-password-2026",
                        },
                    )
                    self.assertEqual(login.status_code, 200)

                    create_payload = {
                        "route_id": "R900",
                        "origin": "Mundra",
                        "destination": "Singapore",
                        "distance_nm": 2800,
                        "transit_days": 9,
                        "transshipments": 1,
                        "route_type": "Standard",
                        "base_freight_usd": 920,
                    }
                    created = client.post("/api/admin/routes", json=create_payload)
                    self.assertEqual(created.status_code, 201)
                    self.assertEqual(created.json()["route"]["route_id"], "R900")

                    duplicate = client.post("/api/admin/routes", json=create_payload)
                    self.assertEqual(duplicate.status_code, 422)
                    formula = client.post(
                        "/api/admin/routes",
                        json={**create_payload, "route_id": "R902", "origin": "=1+1"},
                    )
                    self.assertEqual(formula.status_code, 422)

                    update = client.put(
                        "/api/admin/routes/R900",
                        json={
                            **create_payload,
                            "origin": "Chennai",
                            "distance_nm": 3000,
                            "route_id": "ignored",
                        },
                    )
                    self.assertEqual(update.status_code, 200)
                    self.assertEqual(update.json()["route"]["origin"], "Chennai")
                    self.assertEqual(update.json()["route"]["distance_nm"], 3000)
                    self.assertEqual(update.json()["route"]["carrier"], None)

                    with patch.object(
                        main,
                        "list_quotations",
                        return_value=[{"route_id": "R900"}],
                    ):
                        protected_delete = client.delete("/api/admin/routes/R900")
                    self.assertEqual(protected_delete.status_code, 409)

                    added_for_delete = client.post(
                        "/api/admin/routes",
                        json={**create_payload, "route_id": "R901"},
                    )
                    self.assertEqual(added_for_delete.status_code, 201)
                    deleted = client.delete("/api/admin/routes/R901")
                    self.assertEqual(deleted.status_code, 200)
                    self.assertIsNone(agent.get_route("R901"))
                    self.assertEqual(agent.get_route("R900")["origin"], "Chennai")
                    self.assertEqual(agent.get_route("R001")["carrier"], "Example Line")

    def test_admin_can_manage_pricing_csv_and_changes_apply_to_routes(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            route_csv_path = Path(temporary_directory) / "routes.csv"
            route_csv_path.write_text(
                "route_id,origin,destination,distance_nm,transit_days,"
                "transshipments,route_type,base_freight_usd\n"
                "R001,Chennai,Rotterdam,8650,24,1,Standard,1850\n"
                "R900,Mundra,Singapore,2800,9,1,Standard,920\n",
                encoding="utf-8",
            )
            pricing_csv_path = Path(temporary_directory) / "pricing.csv"
            pricing_csv_path.write_text(
                "pricing_id,route_id,fuel_surcharge_usd,port_charge_usd,"
                "demand_factor,risk_surcharge_usd,target_margin_percent\n"
                "P001,R001,100,75,1,50,15\n",
                encoding="utf-8",
            )
            route_agent = main.RouteAgent(str(route_csv_path))
            pricing_agent = main.PricingAgent(str(pricing_csv_path))
            with (
                patch.object(main, "route_agent", route_agent),
                patch.object(main, "pricing_agent", pricing_agent),
                patch.object(main.quotation_service, "route_agent", route_agent),
                patch.object(main.quotation_service, "pricing_agent", pricing_agent),
            ):
                with TestClient(main.app) as client:
                    self.assertEqual(
                        client.get("/api/admin/pricing").status_code,
                        401,
                    )
                    login = post_with_captcha(
                        client,
                        "/api/auth/login",
                        {
                            "email": "admin@example.com",
                            "password": "a-secure-test-password-2026",
                        },
                    )
                    self.assertEqual(login.status_code, 200)

                    records = client.get("/api/admin/pricing")
                    self.assertEqual(records.status_code, 200)
                    self.assertEqual(records.json()["pricing"][0]["pricing_id"], "P001")

                    updated = client.put(
                        "/api/admin/pricing/P001",
                        json={
                            "route_id": "R001",
                            "fuel_surcharge_usd": 125,
                            "port_charge_usd": 75,
                            "demand_factor": 1.1,
                            "risk_surcharge_usd": 50,
                            "target_margin_percent": 20,
                        },
                    )
                    self.assertEqual(updated.status_code, 200)
                    self.assertEqual(
                        updated.json()["pricing"]["fuel_surcharge_usd"],
                        125,
                    )
                    updated_route = next(
                        route
                        for route in client.get("/api/routes").json()["routes"]
                        if route["route_id"] == "R001"
                    )
                    self.assertEqual(updated_route["pricing_status"], "success")
                    self.assertEqual(
                        updated_route["selling_price_per_container_usd"],
                        2887.5,
                    )

                    created = client.post(
                        "/api/admin/pricing",
                        json={
                            "pricing_id": "P900",
                            "route_id": "R900",
                            "fuel_surcharge_usd": 80,
                            "port_charge_usd": 30,
                            "demand_factor": 1,
                            "risk_surcharge_usd": 20,
                            "target_margin_percent": 15,
                        },
                    )
                    self.assertEqual(created.status_code, 201)
                    duplicate_route = client.post(
                        "/api/admin/pricing",
                        json={
                            **created.json()["pricing"],
                            "pricing_id": "P901",
                        },
                    )
                    self.assertEqual(duplicate_route.status_code, 422)

                    invalid_margin = client.put(
                        "/api/admin/pricing/P001",
                        json={
                            "route_id": "R001",
                            "fuel_surcharge_usd": 125,
                            "port_charge_usd": 75,
                            "demand_factor": 1.1,
                            "risk_surcharge_usd": 50,
                            "target_margin_percent": 100,
                        },
                    )
                    self.assertEqual(invalid_margin.status_code, 422)
                    deleted = client.delete("/api/admin/pricing/P900")
                    self.assertEqual(deleted.status_code, 200)
                    self.assertIsNone(pricing_agent.get_pricing("P900"))

    def test_admin_routes_require_a_valid_session(self):
        self.remove_pricing_for_route("R025")
        with TestClient(main.app) as client:
            self.assertEqual(client.get("/api/auth/me").status_code, 401)
            self.assertEqual(client.get("/api/routes").status_code, 401)

            bad_login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "admin@example.com",
                    "password": "wrong-password",
                },
            )
            self.assertEqual(bad_login.status_code, 401)
            self.assertEqual(client.get("/api/auth/me").status_code, 401)

            login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "ADMIN@example.com",
                    "password": "a-secure-test-password-2026",
                },
            )
            self.assertEqual(login.status_code, 200)
            self.assertEqual(
                login.json()["user"]["email"],
                "admin@example.com",
            )
            self.assertEqual(client.get("/api/auth/me").status_code, 200)

            routes = client.get("/api/routes")
            self.assertEqual(routes.status_code, 200)
            route_catalog = routes.json()["routes"]
            self.assertGreaterEqual(len(route_catalog), 10)
            priced_route = next(
                route for route in route_catalog if route["route_id"] == "R001"
            )
            self.assertEqual(priced_route["pricing_status"], "success")
            self.assertEqual(
                priced_route["selling_price_per_container_usd"],
                2441.18,
            )
            self.assertEqual(
                priced_route["pricing"]["operating_cost_usd"],
                2075.0,
            )
            self.assertEqual(priced_route["total_profit_usd"], 366.18)
            added_route = next(
                route for route in route_catalog if route["route_id"] == "R025"
            )
            self.assertEqual(added_route["origin"], "Mundra")
            self.assertEqual(added_route["destination"], "Los Angeles")
            self.assertEqual(added_route["base_freight_usd"], 2350.0)
            self.assertEqual(added_route["via_ports"], [])
            self.assertIsNone(added_route["carrier"])
            self.assertEqual(added_route["pricing_status"], "not_found")

            analysis = client.post(
                "/api/routes/analyze",
                json={
                    "origin": "Chennai",
                    "destination": "Rotterdam",
                    "cargo_type": "electronics",
                    "containers": 2,
                },
            )
            self.assertEqual(analysis.status_code, 200)
            self.assertEqual(
                analysis.json()["estimated_total_freight_usd"],
                3700.0,
            )
            self.assertEqual(analysis.json()["via_ports"], [])

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            self.assertEqual(client.get("/api/auth/me").status_code, 401)

    def test_customer_registration_quotes_and_admin_account_creation(self):
        self.remove_pricing_for_route("R011")
        with TestClient(main.app) as client:
            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "Casey Customer",
                    "pronouns": "She/Her",
                    "email": "casey@example.com",
                    "password": "customer-password-2026",
                    "role": "admin",
                    "organization": "Northstar Imports",
                    "phone": "+1 555 0100",
                    "country": "United States",
                    "state": "California",
                    "address": "123 Harbor Street",
                    "pincode": "94105",
                },
            )
            self.assertEqual(registration.status_code, 201)
            self.assertEqual(registration.json()["user"]["role"], "user")
            current_user = client.get("/api/auth/me").json()["user"]
            self.assertEqual(current_user["role"], "user")
            self.assertEqual(current_user["pronouns"], "She/Her")
            self.assertEqual(current_user["organization"], "Northstar Imports")
            self.assertEqual(current_user["designation"], "")
            self.assertEqual(current_user["phone"], "+1 555 0100")
            self.assertEqual(current_user["country"], "United States")
            self.assertEqual(current_user["state"], "California")
            self.assertEqual(current_user["address"], "123 Harbor Street")
            self.assertEqual(current_user["pincode"], "94105")
            profile_update = client.patch(
                "/api/auth/profile",
                json={"designation": "Freight Manager", "phone": "+1 555 0111"},
            )
            self.assertEqual(profile_update.status_code, 200)
            self.assertEqual(profile_update.json()["user"]["designation"], "Freight Manager")
            self.assertEqual(profile_update.json()["user"]["phone"], "+1 555 0111")
            pronoun_update = client.patch(
                "/api/auth/profile",
                json={"pronouns": "He/Him"},
            )
            self.assertEqual(pronoun_update.status_code, 200)
            self.assertEqual(pronoun_update.json()["user"]["pronouns"], "He/Him")
            self.assertEqual(
                client.get("/api/auth/me").json()["user"]["phone"],
                "+1 555 0111",
            )
            self.assertEqual(client.get("/api/auth/me").json()["user"]["pronouns"], "He/Him")
            self.assertEqual(client.get("/api/admin/users").status_code, 403)

            customer_routes = client.get("/api/routes").json()["routes"]
            customer_route = next(
                route for route in customer_routes if route["route_id"] == "R001"
            )
            self.assertEqual(
                customer_route["selling_price_per_container_usd"],
                2441.18,
            )
            self.assertEqual(
                customer_route["pricing"]["operating_cost_usd"],
                2075.0,
            )
            self.assertEqual(
                customer_route["margin"]["target_margin_percent"],
                15.0,
            )
            self.assertEqual(customer_route["base_freight_usd"], 1850.0)
            for field in (
                "total_profit_usd",
            ):
                self.assertNotIn(field, customer_route)
            self.assertNotIn(
                "profit_per_container_usd",
                customer_route["margin"],
            )

            customer_analysis = client.post(
                "/api/routes/analyze",
                json={
                    "origin": "Chennai",
                    "destination": "Rotterdam",
                    "cargo_type": "electronics",
                    "containers": 2,
                },
            )
            self.assertEqual(customer_analysis.status_code, 200)
            self.assertEqual(
                customer_analysis.json()["total_quotation_usd"],
                4882.36,
            )
            self.assertEqual(
                customer_analysis.json()["pricing"]["operating_cost_usd"],
                2075.0,
            )
            self.assertEqual(
                customer_analysis.json()["base_freight_usd"],
                1850.0,
            )
            self.assertNotIn("total_profit_usd", customer_analysis.json())
            self.assertNotIn(
                "profit_per_container_usd",
                customer_analysis.json()["margin"],
            )

            created_quote = client.post(
                "/api/quotations",
                json={
                    "route_id": "R001",
                    "cargo_type": "electronics",
                    "containers": 2,
                },
            )
            self.assertEqual(created_quote.status_code, 201)
            self.assertEqual(
                created_quote.json()["selling_price_per_container_usd"],
                2441.18,
            )
            self.assertEqual(
                created_quote.json()["total_quotation_usd"],
                4882.36,
            )
            self.assertEqual(
                created_quote.json()["pricing"]["operating_cost_usd"],
                2075.0,
            )
            self.assertEqual(
                created_quote.json()["margin"]["target_margin_percent"],
                15.0,
            )
            self.assertEqual(
                created_quote.json()["base_freight_usd_per_container"],
                1850.0,
            )
            for field in (
                "total_profit_usd",
            ):
                self.assertNotIn(field, created_quote.json())
            self.assertNotIn(
                "profit_per_container_usd",
                created_quote.json()["margin"],
            )
            self.assertEqual(created_quote.json()["shipment_status"], "Not booked")
            listed_quotes = client.get("/api/quotations").json()["quotations"]
            self.assertEqual(len(listed_quotes), 1)
            self.assertEqual(listed_quotes[0]["total_quotation_usd"], 4882.36)
            self.assertNotIn("total_profit_usd", listed_quotes[0])

            generated_quote = client.post(
                "/api/quotations/generate",
                json={
                    "origin": "Chennai",
                    "destination": "Rotterdam",
                    "cargo_type": "electronics",
                    "containers": 2,
                },
            )
            self.assertEqual(generated_quote.status_code, 200)
            self.assertEqual(
                generated_quote.json()["total_quotation_usd"],
                4882.36,
            )
            self.assertEqual(
                generated_quote.json()["pricing"]["operating_cost_usd"],
                2075.0,
            )
            self.assertEqual(
                generated_quote.json()["margin"]["target_margin_percent"],
                15.0,
            )
            self.assertNotIn("profit_per_container_usd", generated_quote.json()["margin"])
            self.assertNotIn("total_profit_usd", generated_quote.json())
            self.assertNotIn(
                "total_profit_usd",
                generated_quote.json()["quotation"],
            )

            unavailable_pricing = client.post(
                "/api/quotations",
                json={
                    "route_id": "R011",
                    "cargo_type": "electronics",
                    "containers": 1,
                },
            )
            self.assertEqual(unavailable_pricing.status_code, 422)
            self.assertIn("No pricing data found", unavailable_pricing.json()["detail"])
            self.assertEqual(
                len(client.get("/api/quotations").json()["quotations"]),
                1,
            )
            self.assertEqual(client.get("/api/admin/quotations").status_code, 403)
            self.assertEqual(
                client.patch(
                    "/api/admin/quotations/1/shipment-status",
                    json={"status": "Arrived at destination port"},
                ).status_code,
                403,
            )
            self.assertEqual(
                client.post("/api/auth/register", json=registration.json()["user"]).status_code,
                422,
            )

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            admin_login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "admin@example.com",
                    "password": "a-secure-test-password-2026",
                },
            )
            self.assertEqual(admin_login.status_code, 200)

            created_user = post_with_captcha(
                client,
                "/api/admin/users",
                {
                    "full_name": "Admin Created",
                    "pronouns": "He/Him",
                    "email": "created@example.com",
                    "password": "created-account-password-2026",
                    "organization": "Harbor Trading",
                    "phone": "+44 20 1234 5678",
                    "country": "United Kingdom",
                    "state": "England",
                    "address": "1 Dock Road",
                    "pincode": "E16 1AA",
                },
            )
            self.assertEqual(created_user.status_code, 201)
            self.assertEqual(created_user.json()["user"]["role"], "user")
            self.assertEqual(
                created_user.json()["user"]["organization"], "Harbor Trading"
            )
            self.assertEqual(created_user.json()["user"]["pronouns"], "He/Him")
            listed_customer = next(
                account
                for account in client.get("/api/admin/users").json()["users"]
                if account["email"] == "created@example.com"
            )
            self.assertEqual(listed_customer["designation"], "")
            self.assertEqual(listed_customer["pronouns"], "He/Him")
            self.assertEqual(listed_customer["pincode"], "E16 1AA")
            admin_quotes = client.get("/api/admin/quotations").json()["quotations"]
            self.assertEqual(len(admin_quotes), 1)
            self.assertEqual(
                admin_quotes[0]["pricing"]["operating_cost_usd"],
                2075.0,
            )
            self.assertEqual(
                admin_quotes[0]["margin"]["target_margin_percent"],
                15.0,
            )
            self.assertNotIn(
                "profit_per_container_usd",
                admin_quotes[0]["margin"],
            )
            self.assertEqual(admin_quotes[0]["total_profit_usd"], 732.36)
            quote_id = admin_quotes[0]["id"]

            status_update = client.patch(
                f"/api/admin/quotations/{quote_id}/status",
                json={"status": "Approved"},
            )
            self.assertEqual(status_update.status_code, 200)
            self.assertEqual(status_update.json()["quotation"]["status"], "Approved")

            shipment_update = client.patch(
                f"/api/admin/quotations/{quote_id}/shipment-status",
                json={"status": "Arrived at destination port"},
            )
            self.assertEqual(shipment_update.status_code, 200)
            updated_shipment = shipment_update.json()["quotation"]
            self.assertEqual(
                updated_shipment["shipment_status"],
                "Arrived at destination port",
            )
            self.assertTrue(updated_shipment["shipment_status_updated_at"])
            invalid_shipment_update = client.patch(
                f"/api/admin/quotations/{quote_id}/shipment-status",
                json={"status": "Somewhere at sea"},
            )
            self.assertEqual(invalid_shipment_update.status_code, 422)

            customer_user_id = created_user.json()["user"]["id"]
            missing_customer_quote = client.post(
                "/api/quotations",
                json={
                    "customer_user_id": 999999,
                    "route_id": "R001",
                    "cargo_type": "electronics",
                    "containers": 1,
                },
            )
            self.assertEqual(missing_customer_quote.status_code, 404)

            assigned_quote = client.post(
                "/api/quotations",
                json={
                    "customer_user_id": customer_user_id,
                    "route_id": "R001",
                    "cargo_type": "electronics",
                    "containers": 1,
                },
            )
            self.assertEqual(assigned_quote.status_code, 201)
            self.assertEqual(
                assigned_quote.json()["customer_email"],
                "created@example.com",
            )
            assigned_quote_id = assigned_quote.json()["id"]
            customer_quotes = client.get(
                f"/api/admin/users/{customer_user_id}/quotations"
            ).json()["quotations"]
            self.assertEqual(
                [quote["id"] for quote in customer_quotes],
                [assigned_quote_id],
            )

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            customer_login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "casey@example.com",
                    "password": "customer-password-2026",
                },
            )
            self.assertEqual(customer_login.status_code, 200)
            casey_quotes = client.get("/api/quotations").json()["quotations"]
            customer_quote = casey_quotes[0]
            self.assertNotEqual(customer_quote["id"], assigned_quote_id)
            self.assertEqual(
                customer_quote["shipment_status"],
                "Arrived at destination port",
            )
            unauthorized_assignment = client.post(
                "/api/quotations",
                json={
                    "customer_user_id": customer_user_id,
                    "route_id": "R001",
                    "cargo_type": "electronics",
                    "containers": 1,
                },
            )
            self.assertEqual(unauthorized_assignment.status_code, 403)
            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            self.assertEqual(
                post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": "created@example.com",
                        "password": "created-account-password-2026",
                    },
                ).status_code,
                200,
            )
            created_customer_quotes = client.get("/api/quotations").json()["quotations"]
            self.assertIn(
                assigned_quote_id,
                [quote["id"] for quote in created_customer_quotes],
            )
            self.assertEqual(client.get("/api/admin/quotations").status_code, 403)

    def test_password_reset_requires_email_and_captcha(self):
        with TestClient(main.app) as client:
            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "Reset Customer",
                    "email": "reset-customer@example.com",
                    "password": "customer-password-2026",
                },
            )
            self.assertEqual(registration.status_code, 201)
            client.post("/api/auth/logout")

            with patch.object(main, "_send_password_reset_email") as send_email:
                unknown_email = post_with_captcha(
                    client,
                    "/api/auth/forgot-password",
                    {"email": "unknown-reset@example.com"},
                )
                self.assertEqual(unknown_email.status_code, 200)
                self.assertFalse(send_email.called)

                reset_requested = post_with_captcha(
                    client,
                    "/api/auth/forgot-password",
                    {"email": "reset-customer@example.com"},
                )
                self.assertEqual(reset_requested.status_code, 200)
                self.assertTrue(send_email.called)
                otp = send_email.call_args.args[1]

            invalid_otp = client.post(
                "/api/auth/verify-reset-otp",
                json={
                    "email": "reset-customer@example.com",
                    "otp": "000000" if otp != "000000" else "000001",
                },
            )
            self.assertEqual(invalid_otp.status_code, 400)

            verified = client.post(
                "/api/auth/verify-reset-otp",
                json={"email": "reset-customer@example.com", "otp": otp},
            )
            self.assertEqual(verified.status_code, 200)
            reset_token = verified.json()["token"]

            reset = client.post(
                "/api/auth/reset-password",
                json={
                    "token": reset_token,
                    "password": "replacement-password-2026",
                },
            )
            self.assertEqual(reset.status_code, 200)
            reused_token = client.post(
                "/api/auth/reset-password",
                json={
                    "token": reset_token,
                    "password": "another-replacement-password-2026",
                },
            )
            self.assertEqual(reused_token.status_code, 400)
            login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "reset-customer@example.com",
                    "password": "replacement-password-2026",
                },
            )
            self.assertEqual(login.status_code, 200)

    def test_supabase_password_reset_updates_supabase_and_local_profile(self):
        email = "supabase-reset-customer@example.com"
        with TestClient(main.app) as client:
            auth.create_user(
                email,
                "original-password-2026",
                "Supabase Reset Customer",
            )

            with patch.object(main.supabase_auth, "is_configured", return_value=True), patch.object(
                main.supabase_auth, "ensure_user", return_value=({}, False)
            ) as ensure_user, patch.object(
                main.supabase_auth, "send_recovery_email"
            ) as send_recovery_email:
                requested = post_with_captcha(
                    client,
                    "/api/auth/forgot-password",
                    {"email": email},
                )
            self.assertEqual(requested.status_code, 200)
            ensure_user.assert_called_once()
            send_recovery_email.assert_called_once_with(email)

            with patch.object(main.supabase_auth, "is_configured", return_value=True), patch.object(
                main.supabase_auth,
                "verify_recovery_otp",
                return_value={
                    "access_token": "supabase-recovery-access-token",
                    "user": {"email": email},
                },
            ):
                verified = client.post(
                    "/api/auth/verify-reset-otp",
                    json={"email": email, "otp": "123456"},
                )
            self.assertEqual(verified.status_code, 200)

            new_password = "new-supabase-password-2026"
            with patch.object(main.supabase_auth, "is_configured", return_value=True), patch.object(
                main.supabase_auth,
                "update_password",
                return_value={"email": email},
            ) as update_password:
                reset = client.post(
                    "/api/auth/reset-password",
                    json={
                        "token": verified.json()["token"],
                        "password": new_password,
                    },
                )
            self.assertEqual(reset.status_code, 200)
            update_password.assert_called_once_with(
                "supabase-recovery-access-token",
                new_password,
            )
            self.assertIsNotNone(auth.authenticate_user(email, new_password))

    def test_z_admin_credentials_can_be_rotated(self):
        with TestClient(main.app) as client:
            with patch.dict(
                os.environ,
                {
                    "ADMIN_EMAIL": "new-admin@example.com",
                    "ADMIN_PASSWORD": "a-different-secure-password-2026",
                },
            ):
                main.initialize_auth_database()
                old_login = post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": "admin@example.com",
                        "password": "a-secure-test-password-2026",
                    },
                )
                new_login = post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": "new-admin@example.com",
                        "password": "a-different-secure-password-2026",
                    },
                )
                self.assertEqual(old_login.status_code, 401)
                self.assertEqual(new_login.status_code, 200)


if __name__ == "__main__":
    unittest.main()
