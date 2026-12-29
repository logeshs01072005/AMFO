import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


_test_directory = tempfile.TemporaryDirectory()
with patch.dict(
    os.environ,
    {
        "AUTH_DB_PATH": str(Path(_test_directory.name) / "users.sqlite3"),
        "ADMIN_EMAIL": "admin@example.com",
        "ADMIN_PASSWORD": "a-secure-test-password-2026",
        "SESSION_SECRET": "test-session-secret-with-at-least-32-characters",
        "COOKIE_SECURE": "false",
    },
):
    from fastapi.testclient import TestClient

    from app import auth
    import main


def _login(client, email, password):
    challenge = client.get("/api/auth/captcha").json()
    match = re.fullmatch(
        r"What is (\d+) ([+-]) (\d+)\?",
        challenge["question"],
    )
    left, operator, right = match.groups()
    left, right = int(left), int(right)
    answer = left + right if operator == "+" else left - right
    return client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": password,
            "captcha_challenge_id": challenge["challenge_id"],
            "captcha_answer": str(answer),
        },
    )


class CargoVerificationApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_database_path = auth.DATABASE_PATH
        auth.DATABASE_PATH = Path(_test_directory.name) / "users.sqlite3"
        with patch.dict(
            os.environ,
            {
                "ADMIN_EMAIL": "admin@example.com",
                "ADMIN_PASSWORD": "a-secure-test-password-2026",
            },
        ):
            auth.initialize_auth_database()

    @classmethod
    def tearDownClass(cls):
        auth.DATABASE_PATH = cls.original_database_path

    def setUp(self):
        self.customer = auth.create_user(
            f"cargo-customer-{id(self)}@example.com",
            "cargo-customer-password",
            "Cargo Customer",
        )
        self.customer_client = TestClient(main.app)
        self.admin_client = TestClient(main.app)
        self.assertEqual(
            _login(
                self.customer_client,
                self.customer["email"],
                "cargo-customer-password",
            ).status_code,
            200,
        )
        self.assertEqual(
            _login(
                self.admin_client,
                "admin@example.com",
                "a-secure-test-password-2026",
            ).status_code,
            200,
        )

    def tearDown(self):
        auth.delete_user(self.customer["id"])
        self.customer_client.close()
        self.admin_client.close()

    def test_catalog_lists_classification_and_allowed_cargo_is_saved(self):
        catalog = self.customer_client.get("/api/cargo-types")
        self.assertEqual(catalog.status_code, 200, catalog.text)
        electronic_goods = next(
            item
            for item in catalog.json()["cargo_types"]
            if item["cargo_name"] == "Electronic Goods"
        )
        self.assertEqual(electronic_goods["status"], "ALLOWED")
        self.assertEqual(electronic_goods["restriction_type"], "General Cargo")

        created = self.customer_client.post(
            "/api/quotations",
            json={
                "route_id": "R001",
                "cargo_type": "Electronic Goods",
                "cargo_source": "catalog",
                "containers": 1,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["cargo_classification_status"], "ALLOWED")
        self.assertEqual(created.json()["cargo_source"], "catalog")

    def test_catalog_pending_cargo_requires_admin_verification_and_restricted_is_blocked(self):
        pending = self.customer_client.post(
            "/api/quotations",
            json={
                "route_id": "R001",
                "cargo_type": "Lithium Batteries",
                "cargo_source": "catalog",
                "containers": 1,
            },
        )
        self.assertEqual(pending.status_code, 201, pending.text)
        self.assertEqual(pending.json()["cargo_classification_status"], "PENDING")
        self.assertIn("Verify", pending.json()["cargo_reason"])

        with patch(
            "main.classify_catalog_cargo",
            return_value={
                "cargo_name": "Controlled Material",
                "restriction_type": "Hazardous Cargo",
                "status": "RESTRICTED",
                "reason": "Not accepted for carriage.",
            },
        ):
            restricted = self.customer_client.post(
                "/api/quotations",
                json={
                    "route_id": "R001",
                    "cargo_type": "Controlled Material",
                    "cargo_source": "catalog",
                    "containers": 1,
                },
            )
        self.assertEqual(restricted.status_code, 422)
        self.assertIn("restricted", restricted.json()["detail"].lower())

    def test_manual_cargo_stays_unknown_until_admin_approval_then_can_be_quoted(self):
        submitted = self.customer_client.post(
            "/api/cargo-verifications",
            json={
                "cargo_name": "Electronic Goods",
                "details": "Custom packaging and battery configuration.",
            },
        )
        self.assertEqual(submitted.status_code, 201, submitted.text)
        request = submitted.json()["verification_request"]
        self.assertEqual(request["classification_status"], "UNKNOWN")
        self.assertEqual(request["workflow_status"], "AWAITING_ADMIN_REVIEW")
        shared_entry = next(
            item
            for item in self.customer_client.get("/api/cargo-types").json()[
                "manual_cargo_types"
            ]
            if item["cargo_name"] == "Electronic Goods"
        )
        self.assertEqual(shared_entry["workflow_status"], "AWAITING_ADMIN_REVIEW")
        self.assertEqual(shared_entry["classification_status"], "UNKNOWN")

        unverified_quote = self.customer_client.post(
            "/api/quotations",
            json={
                "route_id": "R001",
                "cargo_type": "Electronic Goods",
                "cargo_source": "manual",
                "cargo_verification_id": request["id"],
                "containers": 1,
            },
        )
        self.assertEqual(unverified_quote.status_code, 409)

        admin_queue = self.admin_client.get("/api/admin/cargo-verifications")
        self.assertEqual(admin_queue.status_code, 200, admin_queue.text)
        self.assertEqual(
            admin_queue.json()["verification_requests"][0]["id"],
            request["id"],
        )

        needs_more_info = self.admin_client.patch(
            f"/api/admin/cargo-verifications/{request['id']}",
            json={
                "action": "REQUEST_MORE_INFORMATION",
                "comment": "Provide the battery specification and safety sheet.",
            },
        )
        self.assertEqual(needs_more_info.status_code, 200, needs_more_info.text)
        self.assertEqual(
            needs_more_info.json()["verification_request"]["workflow_status"],
            "MORE_INFORMATION_REQUIRED",
        )

        resubmitted = self.customer_client.put(
            f"/api/cargo-verifications/{request['id']}/resubmit",
            json={
                "cargo_name": "Electronic Goods",
                "details": "Battery specification and safety sheet attached.",
            },
        )
        self.assertEqual(resubmitted.status_code, 200, resubmitted.text)
        self.assertEqual(
            resubmitted.json()["verification_request"]["workflow_status"],
            "AWAITING_ADMIN_REVIEW",
        )

        approved = self.admin_client.patch(
            f"/api/admin/cargo-verifications/{request['id']}",
            json={
                "action": "APPROVE",
                "classification_status": "ALLOWED",
                "restriction_type": "General Cargo",
                "reason": "Reviewed the submitted safety data and applicable rules.",
            },
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        history = approved.json()["verification_request"]["history"]
        self.assertEqual(
            [entry["action"] for entry in history],
            ["SUBMITTED", "REQUEST_MORE_INFORMATION", "RESUBMITTED", "APPROVE"],
        )

        other_customer = auth.create_user(
            f"shared-cargo-customer-{id(self)}@example.com",
            "shared-cargo-password",
            "Shared Cargo Customer",
        )
        self.addCleanup(auth.delete_user, other_customer["id"])
        other_client = TestClient(main.app)
        self.addCleanup(other_client.close)
        self.assertEqual(
            _login(
                other_client,
                other_customer["email"],
                "shared-cargo-password",
            ).status_code,
            200,
        )
        shared_cargo = other_client.get("/api/cargo-types").json()[
            "manual_cargo_types"
        ]
        approved_shared_cargo = next(
            item for item in shared_cargo
            if item["cargo_name"] == "Electronic Goods"
        )
        self.assertEqual(approved_shared_cargo["workflow_status"], "APPROVED")
        self.assertEqual(approved_shared_cargo["classification_status"], "ALLOWED")

        shared_quote = other_client.post(
            "/api/quotations",
            json={
                "route_id": "R001",
                "cargo_type": "Electronic Goods",
                "cargo_source": "manual",
                "cargo_verification_id": approved_shared_cargo["verification_id"],
                "containers": 1,
            },
        )
        self.assertEqual(shared_quote.status_code, 201, shared_quote.text)
        self.assertEqual(shared_quote.json()["cargo_classification_status"], "ALLOWED")

        quote = self.customer_client.post(
            "/api/quotations",
            json={
                "route_id": "R001",
                "cargo_type": "Electronic Goods",
                "cargo_source": "manual",
                "cargo_verification_id": request["id"],
                "containers": 1,
            },
        )
        self.assertEqual(quote.status_code, 201, quote.text)
        self.assertEqual(quote.json()["cargo_verification_id"], request["id"])
        self.assertEqual(quote.json()["cargo_classification_status"], "ALLOWED")

    def test_rejected_manual_cargo_cannot_be_quoted(self):
        submitted = self.customer_client.post(
            "/api/cargo-verifications",
            json={"cargo_name": "Unlisted Chemical", "details": "Mixture details."},
        )
        request_id = submitted.json()["verification_request"]["id"]
        rejected = self.admin_client.patch(
            f"/api/admin/cargo-verifications/{request_id}",
            json={
                "action": "REJECT",
                "classification_status": "RESTRICTED",
                "restriction_type": "Hazardous Cargo",
                "reason": "Regulatory classification prohibits this shipment.",
                "comment": "The cargo cannot be accepted.",
            },
        )
        self.assertEqual(rejected.status_code, 200, rejected.text)
        quote = self.customer_client.post(
            "/api/quotations",
            json={
                "route_id": "R001",
                "cargo_type": "Unlisted Chemical",
                "cargo_source": "manual",
                "cargo_verification_id": request_id,
                "containers": 1,
            },
        )
        self.assertEqual(quote.status_code, 422)
        self.assertIn("restricted", quote.json()["detail"].lower())


if __name__ == "__main__":
    unittest.main()
