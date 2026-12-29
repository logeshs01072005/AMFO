import hashlib
from copy import deepcopy
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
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
    def delete_notification(self, notification_id):
        with auth.database_connection() as connection:
            connection.execute(
                "DELETE FROM notifications WHERE id = ?",
                (notification_id,),
            )
            connection.commit()

    def remove_pricing_for_route(self, route_id):
        agent = main.pricing_agent
        original_pricing = agent.pricing
        agent.pricing = agent.pricing[
            agent.pricing["route_id"] != route_id
        ].copy()
        self.addCleanup(setattr, agent, "pricing", original_pricing)

    def test_admin_approval_rechecks_and_applies_changed_price(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "price-recheck@example.com",
            "price-recheck-password",
            "Price Recheck Customer",
        )
        self.addCleanup(auth.delete_user, customer["id"])
        route = main.route_agent.get_route("R001")
        original = main.quotation_service.price_route(
            route_id="R001",
            base_freight=route["base_freight_usd"],
            containers=1,
        )
        changed = deepcopy(original)
        changed["pricing"]["demand_adjusted_cost_usd"] += 100
        changed["quotation"]["total_quotation_usd"] += 100

        with patch.object(
            main.quotation_service,
            "price_route",
            side_effect=[original] + [changed] * 8,
        ):
            with TestClient(main.app) as client:
                self.assertEqual(
                    post_with_captcha(
                        client,
                        "/api/auth/login",
                        {
                            "email": "admin@example.com",
                            "password": "a-secure-test-password-2026",
                        },
                    ).status_code,
                    200,
                )
                created = client.post(
                    "/api/quotations",
                    json={
                        "customer_user_id": customer["id"],
                        "route_id": "R001",
                        "cargo_type": "Electronic Goods",
                        "containers": 1,
                    },
                )
                self.assertEqual(created.status_code, 201)
                self.assertEqual(created.json()["status"], "Submitted")
                quote_id = created.json()["id"]

                set_pending = client.patch(
                    f"/api/admin/quotations/{quote_id}/status",
                    json={"status": "Pending"},
                )
                self.assertEqual(set_pending.status_code, 200)
                self.assertEqual(
                    set_pending.json()["quotation"]["status"],
                    "Pending",
                )

                rechecked = client.patch(
                    f"/api/admin/quotations/{quote_id}/status",
                    json={"status": "Approved"},
                )
                self.assertEqual(rechecked.status_code, 200)
                self.assertTrue(rechecked.json()["price_changed"])
                self.assertEqual(
                    rechecked.json()["quotation"]["status"],
                    "In Review",
                )
                self.assertEqual(
                    rechecked.json()["quotation"]["total_quotation_usd"],
                    changed["quotation"]["total_quotation_usd"],
                )

                approved = client.patch(
                    f"/api/admin/quotations/{quote_id}/status",
                    json={"status": "Approved"},
                )
                self.assertEqual(approved.status_code, 200)
                self.assertFalse(approved.json()["price_changed"])
                self.assertEqual(
                    approved.json()["quotation"]["status"],
                    "Approved",
                )
                self.assertIsNotNone(
                    approved.json()["quotation"]["approved_at"]
                )

    def test_customer_can_recheck_and_resubmit_with_latest_price(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "customer-resubmit@example.com",
            "customer-resubmit-password",
            "Customer Resubmit",
        )
        self.addCleanup(auth.delete_user, customer["id"])
        route = main.route_agent.get_route("R001")
        original = main.quotation_service.price_route(
            route_id="R001",
            base_freight=route["base_freight_usd"],
            containers=1,
        )
        changed = deepcopy(original)
        changed["pricing"]["demand_adjusted_cost_usd"] += 100
        changed["quotation"]["total_quotation_usd"] += 100

        with patch.object(
            main.quotation_service,
            "price_route",
            side_effect=[original, changed, changed, changed],
        ):
            with TestClient(main.app) as client:
                login = post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": customer["email"],
                        "password": "customer-resubmit-password",
                    },
                )
                self.assertEqual(login.status_code, 200)
                created = client.post(
                    "/api/quotations",
                    json={
                        "route_id": "R001",
                        "cargo_type": "Electronic Goods",
                        "containers": 1,
                    },
                )
                self.assertEqual(created.status_code, 201)
                quote_id = created.json()["id"]

                rechecked = client.post(
                    f"/api/quotations/{quote_id}/recheck"
                )
                self.assertEqual(rechecked.status_code, 200)
                self.assertTrue(
                    rechecked.json()["quotation"]["price_changed"]
                )
                self.assertEqual(
                    rechecked.json()["quotation"]["status"],
                    "In Review",
                )

                all_rechecked = client.post("/api/quotations/recheck-all")
                self.assertEqual(all_rechecked.status_code, 200)
                self.assertEqual(all_rechecked.json()["changed_count"], 0)
                self.assertEqual(all_rechecked.json()["unchanged_count"], 1)
                self.assertEqual(
                    all_rechecked.json()["unchanged_quotations"][0]
                    ["status"],
                    "In Review",
                )
                self.assertEqual(
                    all_rechecked.json()["unchanged_quotations"][0]
                    ["live_pricing_summary"]["total_quotation_usd"],
                    changed["quotation"]["total_quotation_usd"],
                )

                resubmitted = client.post(
                    f"/api/quotations/{quote_id}/resubmit"
                )
                self.assertEqual(resubmitted.status_code, 200)
                self.assertEqual(
                    resubmitted.json()["old_quotation"]["status"],
                    "Resubmitted",
                )
                self.assertEqual(
                    resubmitted.json()["quotation"]["status"],
                    "Submitted",
                )
                self.assertEqual(
                    resubmitted.json()["quotation"]["total_quotation_usd"],
                    changed["quotation"]["total_quotation_usd"],
                )
                admin_id = next(
                    account["id"]
                    for account in auth.list_users()
                    if account["role"] == "admin"
                )
                for notification in auth.list_notifications(admin_id):
                    if (
                        "New quote" in notification["title"]
                        or "Quotation resubmitted" in notification["title"]
                    ):
                        self.delete_notification(notification["id"])

    def test_booked_quotes_are_not_rechecked_or_repriced(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "locked-quote@example.com",
            "locked-quote-password",
            "Locked Quote Customer",
        )
        self.addCleanup(auth.delete_user, customer["id"])

        with TestClient(main.app) as client:
            login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": customer["email"],
                    "password": "locked-quote-password",
                },
            )
            self.assertEqual(login.status_code, 200)
            created = client.post(
                "/api/quotations",
                json={
                    "route_id": "R001",
                    "cargo_type": "Electronic Goods",
                    "containers": 1,
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            quote_id = created.json()["id"]
            original_quote = next(
                quote
                for quote in auth.list_quotations(customer["id"])
                if quote["id"] == quote_id
            )
            self.assertTrue(
                auth.update_shipment_status(quote_id, "In transit", "Not booked")
            )

            with patch.object(main.quotation_service, "price_route") as price_route:
                rechecked = client.post("/api/quotations/recheck-all")
                self.assertEqual(rechecked.status_code, 200, rechecked.text)
                self.assertEqual(rechecked.json()["skipped_count"], 1)
                self.assertEqual(rechecked.json()["changed_count"], 0)
                self.assertEqual(price_route.call_count, 0)

                single_recheck = client.post(
                    f"/api/quotations/{quote_id}/recheck"
                )
                self.assertEqual(single_recheck.status_code, 409)

            final_quote = next(
                quote
                for quote in auth.list_quotations(customer["id"])
                if quote["id"] == quote_id
            )
            self.assertEqual(final_quote["shipment_status"], "In transit")
            self.assertEqual(
                final_quote["pricing_snapshot"],
                original_quote["pricing_snapshot"],
            )
            self.assertEqual(
                final_quote["weather_snapshot"],
                original_quote["weather_snapshot"],
            )

    def test_price_change_blocks_booking_and_creates_customer_revision(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "booking-price-change@example.com",
            "booking-price-change-password",
            "Booking Price Change Customer",
        )
        self.addCleanup(auth.delete_user, customer["id"])

        with TestClient(main.app) as admin_client:
            login = post_with_captcha(
                admin_client,
                "/api/auth/login",
                {
                    "email": "admin@example.com",
                    "password": "a-secure-test-password-2026",
                },
            )
            self.assertEqual(login.status_code, 200)
            created = admin_client.post(
                "/api/quotations",
                json={
                    "customer_user_id": customer["id"],
                    "route_id": "R001",
                    "cargo_type": "Electronic Goods",
                    "containers": 1,
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            quote_id = created.json()["id"]
            original_quote = next(
                quote for quote in auth.list_quotations()
                if quote["id"] == quote_id
            )
            original_pricing = original_quote["pricing_snapshot"]
            changed_pricing = deepcopy(original_pricing)
            changed_pricing["pricing"]["port_charge_usd"] += 40
            changed_pricing["quotation"]["total_quotation_usd"] += 40
            self.assertTrue(
                auth.update_quotation_status(quote_id, "APPROVED")
            )

            with patch.object(
                main.quotation_service,
                "price_route",
                return_value=changed_pricing,
            ):
                booking = admin_client.patch(
                    f"/api/admin/quotations/{quote_id}/shipment-status",
                    json={"status": "Booked"},
                )
            self.assertEqual(booking.status_code, 409)
            revised_quote = next(
                quote for quote in auth.list_quotations()
                if quote["id"] == quote_id
            )
            self.assertEqual(revised_quote["shipment_status"], "Not booked")
            self.assertEqual(revised_quote["status"], "REVISION_REQUIRED")
            self.assertEqual(
                revised_quote["original_data"]["pricing"],
                original_pricing,
            )
            self.assertEqual(
                revised_quote["pricing_snapshot"],
                changed_pricing,
            )

    def test_customer_can_edit_and_resubmit_revision_without_losing_original_quote(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "customer-edit-revision@example.com",
            "customer-edit-revision-password",
            "Revision Editor",
        )
        self.addCleanup(auth.delete_user, customer["id"])

        with TestClient(main.app) as client:
            login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": customer["email"],
                    "password": "customer-edit-revision-password",
                },
            )
            self.assertEqual(login.status_code, 200)
            created = client.post(
                "/api/quotations",
                json={
                    "route_id": "R001",
                    "cargo_type": "Electronic Goods",
                    "containers": 1,
                },
            )
            self.assertEqual(created.status_code, 201)
            quote_id = created.json()["id"]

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
            revision = client.post(
                f"/api/admin/quotations/{quote_id}/revision",
                json={
                    "change_reason": "ROUTE_CHANGE",
                    "admin_note": "Please review the revised route and schedule.",
                    "alternative_options": [
                        {"label": "Use alternative service", "route_id": "R002"}
                    ],
                    "expires_hours": 24,
                },
            )
            self.assertEqual(revision.status_code, 200)

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            customer_login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": customer["email"],
                    "password": "customer-edit-revision-password",
                },
            )
            self.assertEqual(customer_login.status_code, 200)
            resubmitted = client.post(
                f"/api/quotations/{quote_id}/respond",
                json={
                    "action": "SELECT_ALTERNATIVE",
                    "alternative_index": 0,
                    "route_id": "R002",
                    "cargo_type": "Electronic Goods",
                    "containers": 2,
                },
            )
            self.assertEqual(resubmitted.status_code, 200)
            updated_quote = resubmitted.json()["quotation"]
            self.assertEqual(updated_quote["id"], quote_id)
            self.assertEqual(updated_quote["status"], "Resubmitted")
            self.assertEqual(updated_quote["route_id"], "R002")
            self.assertEqual(updated_quote["containers"], 2)
            self.assertEqual(updated_quote["original_data"]["route_id"], "R001")

            with auth.database_connection() as connection:
                revisions = connection.execute(
                    "SELECT version, status FROM quotation_revisions WHERE quotation_id = ? ORDER BY version",
                    (quote_id,),
                ).fetchall()
            self.assertEqual(
                [(row["version"], row["status"]) for row in revisions],
                [(2, "REVISION_REQUIRED"), (3, "RESUBMITTED")],
            )
            admin_id = next(
                account["id"]
                for account in auth.list_users()
                if account["role"] == "admin"
            )
            quote_label = f"Q-{quote_id:04d}"
            for notification in auth.list_notifications(admin_id):
                if quote_label in notification["title"]:
                    self.delete_notification(notification["id"])

    def test_admin_can_deactivate_and_reactivate_customer_without_deleting_quotations(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "deactivation@example.com",
            "deactivation-password",
            "Deactivation Customer",
        )
        self.addCleanup(auth.delete_user, customer["id"])
        quote_id = auth.create_quotation(
            customer["id"],
            customer["full_name"],
            "R001",
            "electronics",
            2,
        )

        with patch.object(main.supabase_auth, "is_configured", return_value=False):
            with TestClient(main.app) as client:
                self.assertEqual(
                    post_with_captcha(
                        client,
                        "/api/auth/login",
                        {
                            "email": "admin@example.com",
                            "password": "a-secure-test-password-2026",
                        },
                    ).status_code,
                    200,
                )
                response = client.patch(
                    f"/api/admin/users/{customer['id']}/deactivate"
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["user"]["is_active"], 0)
                self.assertIsNotNone(response.json()["user"]["deactivated_at"])
                self.assertIn(
                    customer["id"],
                    [
                        account["id"]
                        for account in client.get(
                            "/api/admin/users/deactivated"
                        ).json()["users"]
                    ],
                )
                self.assertEqual(
                    post_with_captcha(
                        client,
                        "/api/auth/login",
                        {
                            "email": customer["email"],
                            "password": "deactivation-password",
                        },
                    ).status_code,
                    401,
                )
                self.assertIn(
                    quote_id,
                    [quote["id"] for quote in auth.list_quotations(customer["id"])],
                )
                reactivated = client.patch(
                    f"/api/admin/users/{customer['id']}/reactivate"
                )
                self.assertEqual(reactivated.status_code, 200)
                self.assertEqual(reactivated.json()["user"]["is_active"], 1)
                customer_login = post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": customer["email"],
                        "password": "deactivation-password",
                    },
                )

        self.assertEqual(customer_login.status_code, 200)
        self.assertIn(
            quote_id,
            [quote["id"] for quote in auth.list_quotations(customer["id"])],
        )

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

    def test_customer_quotation_and_admin_status_change_create_private_notifications(self):
        email = "notifications-customer@example.com"
        with TestClient(main.app) as client:
            admin_login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "admin@example.com",
                    "password": "a-secure-test-password-2026",
                },
            )
            self.assertEqual(admin_login.status_code, 200)
            admin_id = next(
                account["id"]
                for account in auth.list_users()
                if account["email"] == "admin@example.com"
            )
            with auth.database_connection() as connection:
                connection.execute(
                    "DELETE FROM notifications WHERE user_id = ?",
                    (admin_id,),
                )
                connection.commit()

            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "Notifications Customer",
                    "email": email,
                    "password": "notifications-customer-password",
                },
            )
            self.assertEqual(registration.status_code, 201)
            customer_id = registration.json()["user"]["id"]
            self.addCleanup(auth.delete_user, customer_id)

            routes = client.get("/api/routes").json()["routes"]
            route = next(item for item in routes if item["pricing_status"] == "success")
            quote_response = client.post(
                "/api/quotations",
                json={
                    "route_id": route["route_id"],
                    "cargo_type": "Electronic Goods",
                    "containers": 2,
                },
            )
            self.assertEqual(quote_response.status_code, 201)
            quote_id = quote_response.json()["id"]

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            self.assertEqual(
                post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": "admin@example.com",
                        "password": "a-secure-test-password-2026",
                    },
                ).status_code,
                200,
            )
            admin_notifications = client.get("/api/notifications").json()
            self.assertEqual(admin_notifications["unread_count"], 1)
            admin_notification_id = admin_notifications["notifications"][0]["id"]
            self.addCleanup(self.delete_notification, admin_notification_id)
            self.assertIn(
                str(quote_id),
                admin_notifications["notifications"][0]["title"],
            )
            status_update = client.patch(
                f"/api/admin/quotations/{quote_id}/status",
                json={"status": "Approved"},
            )
            self.assertEqual(status_update.status_code, 200)
            customer_notification_id = next(
                account["id"]
                for account in auth.list_users()
                if account["email"] == email
            )
            self.assertEqual(customer_notification_id, customer_id)

            self.assertEqual(client.post("/api/auth/logout").status_code, 200)
            self.assertEqual(
                post_with_captcha(
                    client,
                    "/api/auth/login",
                    {
                        "email": email,
                        "password": "notifications-customer-password",
                    },
                ).status_code,
                200,
            )
            customer_notifications = client.get("/api/notifications").json()
            self.assertEqual(customer_notifications["unread_count"], 2)
            self.assertTrue(
                any(
                    "Quote submitted" in notification["title"]
                    for notification in customer_notifications["notifications"]
                )
            )
            self.assertTrue(
                any(
                    "Approved" in notification["message"]
                    for notification in customer_notifications["notifications"]
                )
            )
            self.assertEqual(
                client.patch(
                    f"/api/notifications/{admin_notification_id}/read"
                ).status_code,
                404,
            )
            self.assertEqual(
                client.patch("/api/notifications/read-all").status_code,
                200,
            )
            self.assertEqual(
                client.get("/api/notifications").json()["unread_count"],
                0,
            )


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
                    pricing_customer = auth.create_user(
                        "pricing-notifications@example.com",
                        "pricing-notifications-password",
                        "Pricing Notifications",
                    )
                    self.addCleanup(auth.delete_user, pricing_customer["id"])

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
                    pricing_notification = auth.list_notifications(
                        pricing_customer["id"]
                    )[0]
                    self.assertIn("$125.00", pricing_notification["message"])
                    self.assertIn("$75.00", pricing_notification["message"])
                    self.assertIn("$50.00", pricing_notification["message"])
                    self.assertIn("20%", pricing_notification["message"])
                    self.assertIn("$2,887.50", pricing_notification["message"])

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
            self.assertEqual(priced_route["recommendation_type"], "Recommended")
            self.assertEqual(priced_route["recommendation_rank"], 1)
            self.assertIsInstance(priced_route["route_score"], float)
            self.assertIn("transit_score", priced_route["score_breakdown"])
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
                    "cargo_type": "Electronic Goods",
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
                    "cargo_type": "Electronic Goods",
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
                    "cargo_type": "Electronic Goods",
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
                    "cargo_type": "Electronic Goods",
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
                    "cargo_type": "Electronic Goods",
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
                    "cargo_type": "Electronic Goods",
                    "containers": 1,
                },
            )
            self.assertEqual(missing_customer_quote.status_code, 404)

            assigned_quote = client.post(
                "/api/quotations",
                json={
                    "customer_user_id": customer_user_id,
                    "route_id": "R001",
                    "cargo_type": "Electronic Goods",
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

            admin_user_id = auth.get_user_by_email("admin@example.com")["id"]
            admin_purchase = client.post(
                "/api/quotations",
                json={
                    "customer_user_id": admin_user_id,
                    "route_id": "R001",
                    "cargo_type": "Electronic Goods",
                    "containers": 1,
                },
            )
            self.assertEqual(admin_purchase.status_code, 201)
            self.assertEqual(
                admin_purchase.json()["customer_email"],
                "admin@example.com",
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
                    "cargo_type": "Electronic Goods",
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

    def test_phone_profile_remains_contact_information_only(self):
        with TestClient(main.app) as client:
            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "Phone Customer",
                    "email": "phone-customer@example.com",
                    "phone": "+14155550991",
                    "password": "customer-password-2026",
                },
            )
            self.assertEqual(registration.status_code, 201)
            self.assertEqual(registration.json()["user"]["phone"], "+14155550991")
            self.assertNotIn("phone_verified", registration.json()["user"])

            updated = client.patch(
                "/api/auth/profile",
                json={"phone": "+14155550124"},
            )
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["user"]["phone"], "+14155550124")

    def test_stakeholder_feedback_is_private_to_submitter_and_visible_to_admin(self):
        auth.initialize_auth_database()
        customer = auth.create_user(
            "feedback-customer@example.com",
            "feedback-customer-password",
            "Feedback Customer",
        )
        self.addCleanup(auth.delete_user, customer["id"])

        with TestClient(main.app) as client:
            self.assertEqual(client.post("/api/feedback", json={
                "rating": 5,
                "comment": "Great service.",
            }).status_code, 401)

            customer_login = post_with_captcha(
                client,
                "/api/auth/login",
                {
                    "email": "feedback-customer@example.com",
                    "password": "feedback-customer-password",
                },
            )
            self.assertEqual(customer_login.status_code, 200)

            submitted = client.post(
                "/api/feedback",
                json={"rating": 5, "comment": "  Great service.  "},
            )
            self.assertEqual(submitted.status_code, 201)
            feedback = submitted.json()["feedback"]
            self.assertEqual(feedback["comment"], "Great service.")
            self.assertEqual(feedback["role"], "user")
            self.assertEqual(
                client.get("/api/feedback/me").json()["feedback"][0]["id"],
                feedback["id"],
            )
            self.assertEqual(client.get("/api/admin/feedback").status_code, 403)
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
            admin_feedback = client.get("/api/admin/feedback")
            self.assertEqual(admin_feedback.status_code, 200)
            self.assertEqual(
                admin_feedback.json()["feedback"][0]["id"],
                feedback["id"],
            )

            blank_feedback = client.post(
                "/api/feedback",
                json={"rating": 3, "comment": "   "},
            )
            self.assertEqual(blank_feedback.status_code, 422)

    def test_legacy_sms_state_is_removed_and_email_recovery_routes_exist(self):
        main.initialize_auth_database()
        with auth.database_connection() as connection:
            user_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(users)")
            }
            if "phone_verified" not in user_columns:
                connection.execute(
                    "ALTER TABLE users ADD COLUMN phone_verified INTEGER NOT NULL DEFAULT 0"
                )
            for table in (
                "password_reset_tokens",
                "phone_verification_challenges",
                "sms_send_log",
            ):
                connection.execute(
                    f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY)"
                )
            connection.commit()

        with TestClient(main.app) as client:
            for path in (
                "/api/auth/phone/send-verification-code",
                "/api/auth/phone/verify-code",
                "/api/auth/verify-reset-otp",
            ):
                with self.subTest(path=path):
                    self.assertEqual(client.post(path).status_code, 404)
            self.assertIn("/api/auth/forgot-password", main.app.openapi()["paths"])
            self.assertIn(
                "/api/auth/verify-password-reset-otp",
                main.app.openapi()["paths"],
            )
            self.assertIn("/api/auth/reset-password", main.app.openapi()["paths"])

        with auth.database_connection() as connection:
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        self.assertNotIn("password_reset_tokens", tables)
        self.assertNotIn("phone_verification_challenges", tables)
        self.assertNotIn("sms_send_log", tables)
        with auth.database_connection() as connection:
            user_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(users)")
            }
        self.assertNotIn("phone_verified", user_columns)

    def test_password_reset_email_otp_changes_local_and_supabase_password(self):
        email = "email-reset@example.com"
        with TestClient(main.app) as client:
            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "Email Reset Customer",
                    "email": email,
                    "password": "customer-password-2026",
                },
            )
            self.assertEqual(registration.status_code, 201)
            client.post("/api/auth/logout")

            with patch.dict(
                os.environ,
                {
                    "GMAIL_USER": "amfo.test@gmail.com",
                    "GMAIL_APP_PASSWORD": "test-app-password",
                },
            ), patch.object(main, "_send_password_reset_email") as send_email:
                requested = client.post(
                    "/api/auth/forgot-password",
                    json={"email": email},
                )
                self.assertEqual(requested.status_code, 200)
                self.assertIn("If an account exists", requested.json()["message"])
                send_email.assert_called_once()
                sent_email, otp, full_name = send_email.call_args.args
                self.assertEqual(sent_email, email)
                self.assertEqual(full_name, "Email Reset Customer")
                self.assertRegex(otp, r"^\d{6}$")

                repeated = client.post(
                    "/api/auth/forgot-password",
                    json={"email": email},
                )
                self.assertEqual(repeated.status_code, 429)

            wrong_otp = "000000" if otp != "000000" else "000001"
            rejected_verification = client.post(
                "/api/auth/verify-password-reset-otp",
                json={"email": email, "otp": wrong_otp},
            )
            self.assertEqual(rejected_verification.status_code, 400)

            verification = client.post(
                "/api/auth/verify-password-reset-otp",
                json={"email": email, "otp": otp},
            )
            self.assertEqual(verification.status_code, 200)
            self.assertIn(email, auth._password_reset_otps)

            new_password = "replacement-password-2026"
            with patch.object(main.supabase_auth, "is_configured", return_value=True), patch.object(
                main.supabase_auth,
                "ensure_user",
                return_value=({"id": "supabase-user-id"}, False),
            ), patch.object(main.supabase_auth, "set_user_password") as set_password:
                reset = client.post(
                    "/api/auth/reset-password",
                    json={
                        "email": email,
                        "otp": otp,
                        "new_password": new_password,
                    },
                )
            self.assertEqual(reset.status_code, 200)
            set_password.assert_called_once_with("supabase-user-id", new_password)
            self.assertIsNotNone(auth.authenticate_user(email, new_password))
            self.assertIsNone(
                auth.authenticate_user(email, "customer-password-2026")
            )

    def test_password_reset_email_uses_gmail_ssl_credentials(self):
        with patch.dict(
            os.environ,
            {
                "GMAIL_USER": "amfo.test@gmail.com",
                "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
            },
        ), patch.object(main.smtplib, "SMTP_SSL") as smtp_ssl:
            main._send_password_reset_email(
                "customer@example.com",
                "042681",
                "Amara Customer",
            )

        smtp_ssl.assert_called_once()
        self.assertEqual(smtp_ssl.call_args.args[:2], ("smtp.gmail.com", 465))
        server = smtp_ssl.return_value.__enter__.return_value
        server.login.assert_called_once_with("amfo.test@gmail.com", "abcdefghijklmnop")
        message = server.send_message.call_args.args[0]
        self.assertEqual(message["To"], "customer@example.com")
        email_body = message.get_content()
        self.assertIn("Hello Amara Customer,", email_body)
        self.assertIn("042681", email_body)
        self.assertIn("within five minutes", email_body)
        self.assertIn("do not share it with anyone", email_body)
        self.assertIn("Your password will remain unchanged", email_body)

    def test_password_reset_otp_expires_after_five_minutes(self):
        email = "expired-reset@example.com"
        with TestClient(main.app) as client:
            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "Expired Reset Customer",
                    "email": email,
                    "password": "customer-password-2026",
                },
            )
            self.assertEqual(registration.status_code, 201)
            client.post("/api/auth/logout")

            with patch.dict(
                os.environ,
                {
                    "GMAIL_USER": "amfo.test@gmail.com",
                    "GMAIL_APP_PASSWORD": "test-app-password",
                },
            ), patch.object(
                main,
                "_send_password_reset_email",
            ), patch("app.auth.time.monotonic", return_value=1000):
                requested = client.post(
                    "/api/auth/forgot-password",
                    json={"email": email},
                )
                self.assertEqual(requested.status_code, 200)
                challenge = auth._password_reset_otps[email]
                self.assertEqual(challenge.expires_at, 1300)

            expired = client.post(
                "/api/auth/reset-password",
                json={
                    "email": email,
                    "otp": challenge.code,
                    "new_password": "replacement-password-2026",
                },
            )
            self.assertEqual(expired.status_code, 400)

    def test_password_reset_hides_unknown_accounts_and_limits_otp_attempts(self):
        email = "attempt-limit@example.com"
        with TestClient(main.app) as client:
            registration = post_with_captcha(
                client,
                "/api/auth/register",
                {
                    "full_name": "OTP Attempt Customer",
                    "email": email,
                    "password": "customer-password-2026",
                },
            )
            self.assertEqual(registration.status_code, 201)
            client.post("/api/auth/logout")

            with patch.dict(
                os.environ,
                {
                    "GMAIL_USER": "amfo.test@gmail.com",
                    "GMAIL_APP_PASSWORD": "test-app-password",
                },
            ), patch.object(main, "_send_password_reset_email") as send_email:
                unknown = client.post(
                    "/api/auth/forgot-password",
                    json={"email": "not-registered@example.com"},
                )
                self.assertEqual(unknown.status_code, 200)
                self.assertFalse(send_email.called)

                requested = client.post(
                    "/api/auth/forgot-password",
                    json={"email": email},
                )
                self.assertEqual(requested.status_code, 200)
                otp = send_email.call_args.args[1]

            wrong_otp = "000000" if otp != "000000" else "000001"
            for _ in range(3):
                rejected = client.post(
                    "/api/auth/reset-password",
                    json={
                        "email": email,
                        "otp": wrong_otp,
                        "new_password": "replacement-password-2026",
                    },
                )
                self.assertEqual(rejected.status_code, 400)
            correct_after_lockout = client.post(
                "/api/auth/reset-password",
                json={
                    "email": email,
                    "otp": otp,
                    "new_password": "replacement-password-2026",
                },
            )
            self.assertEqual(correct_after_lockout.status_code, 400)
            self.assertIsNone(
                auth.authenticate_user(email, "replacement-password-2026")
            )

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
