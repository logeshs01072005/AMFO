import json
import os
import unittest
from unittest.mock import Mock, patch

from app import supabase_auth


class SupabaseAuthTests(unittest.TestCase):
    def test_migration_password_stays_within_supabase_limit(self):
        with patch("app.supabase_auth.find_user", return_value=None), patch(
            "app.supabase_auth.create_user",
            return_value={"id": "supabase-user-id"},
        ) as create_user:
            user, created = supabase_auth.ensure_user(
                "person@example.com",
                full_name="Person",
            )

        self.assertTrue(created)
        self.assertEqual(user["id"], "supabase-user-id")
        generated_password = create_user.call_args.args[1]
        self.assertLessEqual(len(generated_password.encode("utf-8")), 72)

    def test_sign_in_uses_publishable_key_and_password_grant(self):
        response = Mock()
        response.read.return_value = json.dumps(
            {"access_token": "access-token"}
        ).encode("utf-8")
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.supabase.co",
                "SUPABASE_ANON_KEY": "sb_publishable_test",
                "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_test",
            },
        ):
            with patch(
                "app.supabase_auth.request.urlopen"
            ) as urlopen:
                urlopen.return_value.__enter__.return_value = response
                result = supabase_auth.sign_in(
                    " PERSON@example.com ",
                    "correct-password",
                )

        self.assertEqual(result["access_token"], "access-token")
        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://project.supabase.co/auth/v1/token?grant_type=password",
        )
        self.assertEqual(request.headers["Apikey"], "sb_publishable_test")
        self.assertEqual(
            json.loads(request.data),
            {"email": "person@example.com", "password": "correct-password"},
        )

    def test_recovery_verification_uses_supabase_recovery_type(self):
        response = Mock()
        response.read.return_value = b'{"access_token":"recovery-token"}'
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.supabase.co",
                "SUPABASE_ANON_KEY": "sb_publishable_test",
                "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_test",
            },
        ):
            with patch(
                "app.supabase_auth.request.urlopen"
            ) as urlopen:
                urlopen.return_value.__enter__.return_value = response
                result = supabase_auth.verify_recovery_otp(
                    " PERSON@example.com ",
                    "123456",
                )

        self.assertEqual(result["access_token"], "recovery-token")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://project.supabase.co/auth/v1/verify")
        self.assertEqual(
            json.loads(request.data),
            {
                "email": "person@example.com",
                "token": "123456",
                "type": "recovery",
            },
        )


if __name__ == "__main__":
    unittest.main()
