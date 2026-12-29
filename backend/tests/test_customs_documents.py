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


def _captcha_answer(client):
    challenge = client.get("/api/auth/captcha").json()
    match = re.fullmatch(
        r"What is (\d+) ([+-]) (\d+)\?",
        challenge["question"],
    )
    left, operator, right = match.groups()
    left, right = int(left), int(right)
    return challenge["challenge_id"], str(
        left + right if operator == "+" else left - right
    )


def _login(client, email, password):
    challenge_id, answer = _captcha_answer(client)
    return client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": password,
            "captcha_challenge_id": challenge_id,
            "captcha_answer": answer,
        },
    )


class CustomsDocumentApiTests(unittest.TestCase):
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
        main.CUSTOMS_DOCUMENT_STORAGE = (
            Path(_test_directory.name) / "customs_uploads"
        )

    def setUp(self):
        self.client = TestClient(main.app)
        self.admin_client = TestClient(main.app)
        self.customer = auth.create_user(
            f"document-customer-{id(self)}@example.com",
            "document-customer-password",
            "Document Customer",
        )
        self.assertEqual(
            _login(
                self.client,
                self.customer["email"],
                "document-customer-password",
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
        created = self.client.post(
            "/api/quotations",
            json={
                "route_id": "R002",
                "cargo_type": "Electronic Goods",
                "containers": 1,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.quote_id = created.json()["id"]

    def tearDown(self):
        auth.delete_user(self.customer["id"])
        self.client.close()
        self.admin_client.close()
        if main.CUSTOMS_DOCUMENT_STORAGE.exists():
            for stored_file in main.CUSTOMS_DOCUMENT_STORAGE.iterdir():
                stored_file.unlink()

    def test_customs_assessment_uses_only_quotation_documents_without_csv(self):
        response = self.admin_client.get(
            f"/api/admin/quotations/{self.quote_id}/customs-assessment"
        )
        self.assertEqual(response.status_code, 200, response.text)

        assessment = response.json()["assessment"]
        self.assertEqual(assessment["status"], "success")
        self.assertEqual(assessment["quotation_id"], self.quote_id)
        self.assertEqual(assessment["route_id"], "R002")
        self.assertEqual(
            assessment["missing_documents"],
            ["Commercial Invoice", "Packing List"],
        )
        self.assertIsNone(assessment["hs_code_required"])
        self.assertFalse(assessment["restriction_rules_configured"])
        self.assertIn("Upload or replace", assessment["recommendation"])

    def test_customer_customs_report_is_owner_scoped(self):
        response = self.client.get(
            f"/api/quotations/{self.quote_id}/customs-assessment"
        )
        self.assertEqual(response.status_code, 200, response.text)
        assessment = response.json()["assessment"]
        self.assertEqual(assessment["quotation_id"], self.quote_id)
        self.assertEqual(assessment["route_id"], "R002")
        self.assertEqual(assessment["cargo_type"], "Electronic Goods")
        self.assertEqual(assessment["customs_status"], "WARNING")
        self.assertEqual(
            assessment["admin_customs_status"],
            "PENDING_VERIFICATION",
        )

        other_customer = auth.create_user(
            f"other-document-customer-{id(self)}@example.com",
            "other-document-customer-password",
            "Other Document Customer",
        )
        self.addCleanup(auth.delete_user, other_customer["id"])
        other_client = TestClient(main.app)
        self.addCleanup(other_client.close)
        self.assertEqual(
            _login(
                other_client,
                other_customer["email"],
                "other-document-customer-password",
            ).status_code,
            200,
        )
        forbidden = other_client.get(
            f"/api/quotations/{self.quote_id}/customs-assessment"
        )
        self.assertEqual(forbidden.status_code, 404)

    def test_customer_upload_admin_review_and_private_download(self):
        uploaded = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\ncustoms invoice fixture",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "invoice.pdf",
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        document = uploaded.json()["document"]
        self.assertEqual(document["status"], "PENDING")

        pending = self.admin_client.get("/api/admin/customs-documents")
        self.assertEqual(pending.status_code, 200)
        self.assertEqual(pending.json()["documents"][0]["id"], document["id"])

        rejected_without_comment = self.admin_client.patch(
            f"/api/admin/customs-documents/{document['id']}/review",
            json={"status": "REJECTED", "comment": ""},
        )
        self.assertEqual(rejected_without_comment.status_code, 422)

        reviewed = self.admin_client.patch(
            f"/api/admin/customs-documents/{document['id']}/review",
            json={"status": "APPROVED", "comment": "Document verified."},
        )
        self.assertEqual(reviewed.status_code, 200)
        self.assertEqual(reviewed.json()["document"]["status"], "APPROVED")
        self.assertEqual(len(reviewed.json()["history"]), 1)

        downloaded = self.client.get(
            f"/api/customs-documents/{document['id']}/download"
        )
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.content, b"%PDF-1.7\ncustoms invoice fixture")

    def test_admin_can_upload_documents_to_a_customer_quotation(self):
        created = self.admin_client.post(
            "/api/quotations",
            json={
                "customer_user_id": self.customer["id"],
                "route_id": "R002",
                "cargo_type": "Electronic Goods",
                "containers": 1,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        quote_id = created.json()["id"]

        uploaded = self.admin_client.post(
            f"/api/quotations/{quote_id}/customs-documents",
            content=b"%PDF-1.7\ninvoice for customer",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "invoice.pdf",
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        self.assertEqual(uploaded.json()["document"]["user_id"], self.customer["id"])
        self.assertEqual(
            self.client.get(
                f"/api/quotations/{quote_id}/customs-documents"
            ).json()["documents"][0]["document_type"],
            "Commercial Invoice",
        )

    def test_hs_code_is_saved_and_invalid_format_is_rejected(self):
        created = self.client.post(
            "/api/quotations",
            json={
                "route_id": "R002",
                "cargo_type": "Electronic Goods",
                "containers": 1,
                "hs_code": "850440",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["hs_code"], "850440")

        listed = self.client.get("/api/quotations")
        quote = next(
            item for item in listed.json()["quotations"]
            if item["id"] == created.json()["id"]
        )
        self.assertEqual(quote["hs_code"], "850440")

        invalid = self.client.post(
            "/api/quotations",
            json={
                "route_id": "R002",
                "cargo_type": "Electronic Goods",
                "containers": 1,
                "hs_code": "not-a-code",
            },
        )
        self.assertEqual(invalid.status_code, 422)

    def test_customs_status_waits_for_document_review_and_is_customer_visible(self):
        uploaded = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\ninvoice",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "invoice.pdf",
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        document_id = uploaded.json()["document"]["id"]

        pending_update = self.admin_client.patch(
            f"/api/admin/quotations/{self.quote_id}/customs-status",
            json={"status": "VALID", "comment": ""},
        )
        self.assertEqual(pending_update.status_code, 409)

        reviewed = self.admin_client.patch(
            f"/api/admin/customs-documents/{document_id}/review",
            json={"status": "APPROVED", "comment": "Invoice checked."},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        missing_required_document = self.admin_client.patch(
            f"/api/admin/quotations/{self.quote_id}/customs-status",
            json={"status": "VALID", "comment": ""},
        )
        self.assertEqual(missing_required_document.status_code, 409)

        packing_list = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\npacking list",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Packing List",
                "X-File-Name": "packing-list.pdf",
            },
        )
        self.assertEqual(packing_list.status_code, 201, packing_list.text)
        packing_review = self.admin_client.patch(
            f"/api/admin/customs-documents/{packing_list.json()['document']['id']}/review",
            json={"status": "APPROVED", "comment": "Packing list checked."},
        )
        self.assertEqual(packing_review.status_code, 200, packing_review.text)

        missing_warning_comment = self.admin_client.patch(
            f"/api/admin/quotations/{self.quote_id}/customs-status",
            json={"status": "WARNING", "comment": "  "},
        )
        self.assertEqual(missing_warning_comment.status_code, 422)

        updated = self.admin_client.patch(
            f"/api/admin/quotations/{self.quote_id}/customs-status",
            json={"status": "WARNING", "comment": "Confirm tariff code with broker."},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["quotation"]["customs_status"], "WARNING")
        self.assertEqual(
            updated.json()["customs_assessment"]["customs_status"],
            "WARNING",
        )
        self.assertEqual(
            updated.json()["quotation"]["customs_status_comment"],
            "Confirm tariff code with broker.",
        )

        customer_quote = next(
            item
            for item in self.client.get("/api/quotations").json()["quotations"]
            if item["id"] == self.quote_id
        )
        self.assertEqual(customer_quote["customs_status"], "WARNING")
        self.assertEqual(
            customer_quote["customs_status_comment"],
            "Confirm tariff code with broker.",
        )

        replacement_document = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\ncertificate of origin",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Certificate of Origin",
                "X-File-Name": "certificate-of-origin.pdf",
            },
        )
        self.assertEqual(replacement_document.status_code, 201, replacement_document.text)
        refreshed_quote = next(
            item
            for item in self.client.get("/api/quotations").json()["quotations"]
            if item["id"] == self.quote_id
        )
        self.assertEqual(
            refreshed_quote["customs_status"],
            "PENDING_VERIFICATION",
        )
        self.assertIsNone(refreshed_quote["customs_status_comment"])

    def test_customer_can_manually_select_any_supported_type_but_not_other_users_documents(self):
        uploaded = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\norigin",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Certificate of Origin",
                "X-File-Name": "origin.pdf",
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)

        unsupported_document = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\nunsupported",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Custom Document",
                "X-File-Name": "custom.pdf",
            },
        )
        document_id = uploaded.json()["document"]["id"]
        self.assertEqual(unsupported_document.status_code, 422)

        other_customer = auth.create_user(
            f"other-document-customer-{id(self)}@example.com",
            "other-customer-password",
            "Other Customer",
        )
        self.addCleanup(auth.delete_user, other_customer["id"])
        other_client = TestClient(main.app)
        self.addCleanup(other_client.close)
        self.assertEqual(
            _login(
                other_client,
                other_customer["email"],
                "other-customer-password",
            ).status_code,
            200,
        )
        other_quote = other_client.post(
            "/api/quotations",
            json={
                "route_id": "R002",
                "cargo_type": "Machinery and Equipment",
                "containers": 1,
            },
        )
        self.assertEqual(other_quote.status_code, 201, other_quote.text)
        other_upload = other_client.post(
            f"/api/quotations/{other_quote.json()['id']}/customs-documents",
            content=b"%PDF-1.7\nother customer's invoice",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "other-invoice.pdf",
            },
        )
        self.assertEqual(other_upload.status_code, 201, other_upload.text)

        inaccessible = other_client.get(
            f"/api/customs-documents/{document_id}/download"
        )
        self.assertEqual(inaccessible.status_code, 404)
        cross_account_quote = other_client.get(
            f"/api/quotations/{self.quote_id}/customs-documents"
        )
        self.assertEqual(cross_account_quote.status_code, 404)
        other_quote_documents = other_client.get(
            f"/api/quotations/{other_quote.json()['id']}/customs-documents"
        )
        self.assertEqual(other_quote_documents.status_code, 200)
        self.assertEqual(
            [item["id"] for item in other_quote_documents.json()["documents"]],
            [other_upload.json()["document"]["id"]],
        )

    def test_rejects_mime_mismatch_and_invalid_file_signature(self):
        response = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"not a real PDF",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "invoice.pdf",
            },
        )
        self.assertEqual(response.status_code, 415)

        documents = self.client.get(
            f"/api/quotations/{self.quote_id}/customs-documents"
        )
        self.assertEqual(documents.status_code, 200)
        self.assertEqual(documents.json()["documents"], [])

    def test_prevents_duplicate_pending_upload_and_allows_replacement_after_rejection(self):
        headers = {
            "Content-Type": "application/pdf",
            "X-Document-Type": "Commercial Invoice",
            "X-File-Name": "invoice.pdf",
        }
        first = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\nfirst",
            headers=headers,
        )
        self.assertEqual(first.status_code, 201, first.text)
        document_id = first.json()["document"]["id"]
        quote_status_before_review = next(
            quote for quote in auth.list_quotations(self.customer["id"])
            if quote["id"] == self.quote_id
        )["status"]

        duplicate = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\nsecond",
            headers=headers,
        )
        self.assertEqual(duplicate.status_code, 409)

        rejected = self.admin_client.patch(
            f"/api/admin/customs-documents/{document_id}/review",
            json={"status": "REJECTED", "comment": "Please provide a clearer copy."},
        )
        self.assertEqual(rejected.status_code, 200)
        quote_status_after_rejection = next(
            quote for quote in auth.list_quotations(self.customer["id"])
            if quote["id"] == self.quote_id
        )["status"]
        self.assertEqual(quote_status_after_rejection, quote_status_before_review)

        replacement = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\nreplacement",
            headers=headers,
        )
        self.assertEqual(replacement.status_code, 201, replacement.text)
        self.assertNotEqual(replacement.json()["document"]["id"], document_id)

    def test_admin_can_list_documents_for_one_quotation_without_mixing_quotes(self):
        uploaded = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\ninvoice",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "invoice.pdf",
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)

        other_quote = self.client.post(
            "/api/quotations",
            json={
                "route_id": "R002",
                "cargo_type": "Machinery and Equipment",
                "containers": 1,
            },
        )
        self.assertEqual(other_quote.status_code, 201, other_quote.text)
        other_upload = self.client.post(
            f"/api/quotations/{other_quote.json()['id']}/customs-documents",
            content=b"%PDF-1.7\npacking list",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Packing List",
                "X-File-Name": "packing-list.pdf",
            },
        )
        self.assertEqual(other_upload.status_code, 201, other_upload.text)

        scoped = self.admin_client.get(
            f"/api/admin/customs-documents?quotation_id={self.quote_id}"
        )
        self.assertEqual(scoped.status_code, 200, scoped.text)
        self.assertEqual(
            [item["quotation_id"] for item in scoped.json()["documents"]],
            [self.quote_id],
        )
        self.assertEqual(
            scoped.json()["documents"][0]["user_id"],
            self.customer["id"],
        )

    def test_enforces_streamed_file_size_limit(self):
        with patch.object(main, "CUSTOMS_DOCUMENT_MAX_BYTES", 8):
            response = self.client.post(
                f"/api/quotations/{self.quote_id}/customs-documents",
                content=b"%PDF-1.7\nmore than eight bytes",
                headers={
                    "Content-Type": "application/pdf",
                    "X-Document-Type": "Commercial Invoice",
                    "X-File-Name": "invoice.pdf",
                },
            )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(list(main.CUSTOMS_DOCUMENT_STORAGE.iterdir()), [])

    def test_account_deletion_removes_private_uploaded_files(self):
        uploaded = self.client.post(
            f"/api/quotations/{self.quote_id}/customs-documents",
            content=b"%PDF-1.7\norigin",
            headers={
                "Content-Type": "application/pdf",
                "X-Document-Type": "Commercial Invoice",
                "X-File-Name": "invoice.pdf",
            },
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        document_id = uploaded.json()["document"]["id"]
        document = main.get_customs_document(document_id)
        stored_file = main.CUSTOMS_DOCUMENT_STORAGE / document["storage_key"]
        self.assertTrue(stored_file.is_file())

        with patch.object(main.supabase_auth, "is_configured", return_value=False):
            deleted = self.admin_client.delete(
                f"/api/admin/users/{self.customer['id']}"
            )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertFalse(stored_file.exists())


if __name__ == "__main__":
    unittest.main()
