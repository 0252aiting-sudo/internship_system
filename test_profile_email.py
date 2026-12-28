import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("SECRET_KEY", "unit-test-secret")

import app


class ProfileEmailTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = 42
            session["role"] = "Student"
            session["email"] = "old@example.com"

        self.connection = Mock()
        self.cursor = self.connection.cursor.return_value
        self.cursor.fetchone.return_value = {
            "password_hash": app.generate_password_hash("current-password")
        }

    def test_updates_email_after_current_password_check(self):
        with patch("app.get_db_connection", return_value=self.connection):
            response = self.client.post(
                "/profile",
                data={
                    "email": "new@example.com",
                    "current_password": "current-password"
                }
            )

        self.assertEqual(response.status_code, 302)
        update_query = self.cursor.execute.call_args_list[-1].args[0]
        self.assertIn("UPDATE users SET email", update_query)
        self.assertEqual(
            self.cursor.execute.call_args_list[-1].args[1],
            ("new@example.com", 42)
        )
        with self.client.session_transaction() as session:
            self.assertEqual(session["email"], "new@example.com")

    def test_rejects_wrong_current_password_without_updating_email(self):
        with patch("app.get_db_connection", return_value=self.connection):
            response = self.client.post(
                "/profile",
                data={
                    "email": "new@example.com",
                    "current_password": "wrong-password"
                }
            )

        self.assertEqual(response.status_code, 302)
        self.cursor.execute.assert_called_once()
        with self.client.session_transaction() as session:
            self.assertEqual(session["email"], "old@example.com")


if __name__ == "__main__":
    unittest.main()
