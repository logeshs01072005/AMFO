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
    match = re.fullmatch(r"What is (\d+) ([+-]) (\d+)\?", challenge["question"])
    left, operator, right = match.groups()
    answer = int(left) + int(right) if operator == "+" else int(left) - int(right)
    return client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": password,
            "captcha_challenge_id": challenge["challenge_id"],
            "captcha_answer": str(answer),
        },
    )


class QuotationFeedbackApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(
            os.environ,
            {
                "ADMIN_EMAIL": "admin@example.com",
                "ADMIN_PASSWORD": "a-secure-test-password-2026",
            },
        ):
            auth.initialize_auth_database()

    def setUp(self):
        self.client = TestClient(main.app)
        self.admin_client = TestClient(main.app)
        self.customer = auth.create_user(
            f"quotation-feedback-{id(self)}@example.com",
            "quotation-feedback-customer-password",
            "Quotation Feedback Customer",
        )
        self.quote_id = auth.create_quotation(
            self.customer["id"],
            self.customer["full_name"],
            "R001",
            "General cargo",
            1,
        )
        self.assertEqual(
            _login(
                self.client,
                self.customer["email"],
                "quotation-feedback-customer-password",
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
        self.client.close()
        self.admin_client.close()
        auth.delete_user(self.customer["id"])

    def test_feedback_is_available_after_verification_and_once_per_quote(self):
        feedback_url = f"/api/quotations/{self.quote_id}/feedback"
        pending = self.client.get(feedback_url)
        self.assertEqual(pending.status_code, 200)
        self.assertFalse(pending.json()["can_submit"])
        self.assertEqual(
            self.client.post(
                feedback_url,
                json={"rating": 5, "comment": "Helpful quotation."},
            ).status_code,
            409,
        )

        self.assertTrue(auth.update_quotation_status(self.quote_id, "RESUBMITTED"))
        eligible = self.client.get(feedback_url)
        self.assertTrue(eligible.json()["can_submit"])

        submitted = self.client.post(
            feedback_url,
            json={"rating": 4, "comment": "  Clear and helpful.  "},
        )
        self.assertEqual(submitted.status_code, 201, submitted.text)
        self.assertEqual(submitted.json()["feedback"]["comment"], "Clear and helpful.")
        self.assertEqual(self.client.get(feedback_url).json()["feedback"]["rating"], 4)
        self.assertEqual(
            self.client.post(
                feedback_url,
                json={"rating": 5, "comment": "A second response."},
            ).status_code,
            409,
        )

        admin_feedback = self.admin_client.get(
            f"/api/admin/quotations/{self.quote_id}/feedback"
        )
        self.assertEqual(admin_feedback.status_code, 200)
        self.assertEqual(
            admin_feedback.json()["feedback"]["comment"],
            "Clear and helpful.",
        )
        self.assertEqual(
            self.client.get(
                f"/api/admin/quotations/{self.quote_id}/feedback"
            ).status_code,
            403,
        )

    def test_customer_cannot_read_or_submit_feedback_for_another_quote(self):
        other_customer = auth.create_user(
            f"other-quotation-feedback-{id(self)}@example.com",
            "another-quotation-feedback-password",
            "Another Customer",
        )
        self.addCleanup(auth.delete_user, other_customer["id"])
        other_quote_id = auth.create_quotation(
            other_customer["id"],
            other_customer["full_name"],
            "R001",
            "General cargo",
            1,
        )
        feedback_url = f"/api/quotations/{other_quote_id}/feedback"
        self.assertEqual(self.client.get(feedback_url).status_code, 404)
        self.assertEqual(
            self.client.post(
                feedback_url,
                json={"rating": 5, "comment": "Not my quotation."},
            ).status_code,
            404,
        )
