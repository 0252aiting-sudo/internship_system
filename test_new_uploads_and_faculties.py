import os
import unittest
from io import BytesIO
from unittest.mock import Mock, patch

os.environ.setdefault("SECRET_KEY", "unit-test-secret")

import app


class SupportingDocumentTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = 42
            session["role"] = "Student"

        self.connection = Mock()
        self.cursor = self.connection.cursor.return_value

    def test_saves_multiple_supporting_documents_with_internship(self):
        self.cursor.fetchone.side_effect = [
            {"student_id": 7},
            None
        ]

        with patch("app.get_db_connection", return_value=self.connection):
            response = self.client.post(
                "/student/internship-information",
                data={
                    "company_name": "Example Company",
                    "contact_number": "0123456789",
                    "company_location": "Kuala Lumpur",
                    "start_date": "2026-01-01",
                    "end_date": "2026-06-30",
                    "supporting_documents": [
                        (BytesIO(b"first document"), "transcript.pdf"),
                        (BytesIO(b"second document"), "certificate.docx")
                    ]
                }
            )

        self.assertEqual(response.status_code, 302)
        document_inserts = [
            call for call in self.cursor.execute.call_args_list
            if "INSERT INTO student_supporting_documents" in call.args[0]
        ]
        self.assertEqual(len(document_inserts), 2)
        self.assertEqual(
            document_inserts[0].args[1],
            (7, "transcript.pdf", b"first document")
        )
        self.assertEqual(
            document_inserts[1].args[1],
            (7, "certificate.docx", b"second document")
        )
        self.connection.commit.assert_called_once()

    def test_student_download_query_is_scoped_to_logged_in_owner(self):
        self.cursor.fetchone.return_value = None

        with patch("app.get_db_connection", return_value=self.connection):
            response = self.client.get(
                "/student/supporting-documents/123/download"
            )

        self.assertEqual(response.status_code, 302)
        query, parameters = self.cursor.execute.call_args.args
        self.assertIn("s.user_id = %s", query)
        self.assertEqual(parameters, (123, 42))


class FacultyManagementTests(unittest.TestCase):
    def test_admin_can_add_a_faculty(self):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["role"] = "Admin"

        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = None

        with patch("app.get_db_connection", return_value=connection):
            response = client.post(
                "/admin/faculties",
                data={
                    "action": "add",
                    "faculty_name": "Faculty of Engineering"
                }
            )

        self.assertEqual(response.status_code, 302)
        self.assertIn(
            "INSERT INTO faculties (faculty_name)",
            cursor.execute.call_args.args[0]
        )
        self.assertEqual(
            cursor.execute.call_args.args[1],
            ("Faculty of Engineering",)
        )
        connection.commit.assert_called_once()


class LecturerFacultyTests(unittest.TestCase):
    def _post_lecturer_account(self, faculty_value):
        client = app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["role"] = "Admin"

        faculty_connection = Mock()
        faculty_cursor = faculty_connection.cursor.return_value
        faculty_cursor.fetchall.return_value = [
            {"faculty_id": 1, "faculty_name": "FCIT"}
        ]

        account_connection = Mock()
        account_cursor = account_connection.cursor.return_value
        account_cursor.lastrowid = 22

        with patch(
            "app.get_db_connection",
            side_effect=[faculty_connection, account_connection]
        ), patch(
            "app.connect_email_service",
            return_value=(Mock(), "sender@example.com")
        ), patch("app.send_temporary_password_email"):
            response = client.post(
                "/admin/accounts/create",
                data={
                    "role": "Lecturer",
                    "lecturer_name": "Alex Lecturer",
                    "lecturer_faculty": faculty_value,
                    "email": "alex@example.com"
                }
            )

        lecturer_insert = next(
            call for call in account_cursor.execute.call_args_list
            if "INSERT INTO lecturers" in call.args[0]
        )
        return response, lecturer_insert.args[1]

    def test_saves_optional_lecturer_faculty(self):
        response, parameters = self._post_lecturer_account("FCIT")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(parameters, (22, "Alex Lecturer", "FCIT"))

    def test_lecturer_can_be_created_without_a_faculty(self):
        response, parameters = self._post_lecturer_account("")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(parameters, (22, "Alex Lecturer", None))


if __name__ == "__main__":
    unittest.main()
