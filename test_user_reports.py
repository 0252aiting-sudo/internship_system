import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("SECRET_KEY", "unit-test-secret")

import app


class UserReportTests(unittest.TestCase):
    def test_student_report_uses_authenticated_user_identity(self):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 42
            session["role"] = "Student"

        connection = Mock()
        cursor = connection.cursor.return_value

        with patch("app.get_db_connection", return_value=connection):
            response = client.post(
                "/reports/new",
                data={
                    "category": "Safety or wellbeing",
                    "subject": "Concern",
                    "description": "Please review this situation.",
                    "reporter_user_id": "999"
                }
            )

        self.assertEqual(response.status_code, 302)
        query, parameters = cursor.execute.call_args.args
        self.assertIn("INSERT INTO user_reports", query)
        self.assertEqual(
            parameters,
            (42, "Safety or wellbeing", "Concern", "Please review this situation.")
        )
        connection.commit.assert_called_once()

    def test_missing_report_table_shows_migration_guidance(self):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 42
            session["role"] = "Student"

        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.execute.side_effect = app.mysql.connector.Error(
            errno=1146,
            msg="Table does not exist"
        )

        with patch("app.get_db_connection", return_value=connection):
            response = client.post(
                "/reports/new",
                data={
                    "category": "Safety or wellbeing",
                    "subject": "Concern",
                    "description": "Please review this situation."
                }
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            b"migrations/20261228_user_reports.sql",
            response.data
        )
        connection.rollback.assert_called_once()

    def test_non_admin_cannot_open_report_inbox(self):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 42
            session["role"] = "Lecturer"

        with patch("app.get_db_connection") as get_connection:
            response = client.get("/admin/reports")

        self.assertEqual(response.status_code, 302)
        get_connection.assert_not_called()

    def test_admin_can_update_report_status(self):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["role"] = "Admin"

        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = {"report_id": 8}

        with patch("app.get_db_connection", return_value=connection):
            response = client.post(
                "/admin/reports/8/status",
                data={"status": "In Progress"}
            )

        self.assertEqual(response.status_code, 302)
        update_call = cursor.execute.call_args_list[-1]
        self.assertIn("UPDATE user_reports", update_call.args[0])
        self.assertEqual(update_call.args[1], ("In Progress", 8))
        connection.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
