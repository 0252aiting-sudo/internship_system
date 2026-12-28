import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("SECRET_KEY", "unit-test-secret")

import app


class EmailNotificationTests(unittest.TestCase):
    def test_connects_to_gmail_with_starttls(self):
        context = object()

        with patch.dict(
            os.environ,
            {
                "MAIL_SERVER": "smtp.gmail.com",
                "MAIL_PORT": "587",
                "MAIL_USERNAME": "sender@example.com",
                "MAIL_PASSWORD": "app-password",
                "MAIL_FROM": "sender@example.com"
            },
            clear=False
        ), patch("app.smtplib.SMTP") as smtp_factory, patch(
            "app.ssl.create_default_context",
            return_value=context
        ):
            smtp, sender = app.connect_email_service()

        smtp_factory.assert_called_once_with(
            "smtp.gmail.com",
            587,
            timeout=20
        )
        smtp.starttls.assert_called_once_with(context=context)
        smtp.login.assert_called_once_with(
            "sender@example.com",
            "app-password"
        )
        self.assertEqual(sender, "sender@example.com")

    def test_rejects_missing_mail_credentials(self):
        with patch.dict(
            os.environ,
            {"MAIL_USERNAME": "", "MAIL_PASSWORD": ""},
            clear=False
        ):
            with self.assertRaises(RuntimeError):
                app.connect_email_service()

    def test_sends_temporary_password_and_force_change_instructions(self):
        smtp = Mock()

        app.send_temporary_password_email(
            smtp,
            "sender@example.com",
            "student@example.com",
            "Sample Student",
            "temporary-test-password"
        )

        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "student@example.com")
        self.assertEqual(message["From"], "sender@example.com")
        self.assertIn("temporary-test-password", message.get_content())
        self.assertIn(
            "change this password after your first login",
            message.get_content()
        )


if __name__ == "__main__":
    unittest.main()
