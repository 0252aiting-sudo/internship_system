import os
import secrets
import smtplib
import ssl
import mysql.connector
import csv
import io
import tempfile
from io import BytesIO
import time
from email.message import EmailMessage

from dotenv import load_dotenv
from werkzeug.security import check_password_hash, generate_password_hash
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file, Response, g
from werkzeug.utils import secure_filename
from datetime import date
from mysql.connector.pooling import MySQLConnectionPool
from threading import Lock

load_dotenv()

app = Flask(__name__)
@app.before_request
def start_request_timer():
    g.request_start_time = time.perf_counter()


@app.after_request
def log_request_time(response):
    start_time = getattr(g, "request_start_time", None)

    if start_time is not None:
        elapsed = time.perf_counter() - start_time

        app.logger.warning(
            "REQUEST TIME: %s %s - %.3f seconds - Status: %s",
            request.method,
            request.path,
            elapsed,
            response.status_code
        )

    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"

    return response

app.secret_key = os.getenv("SECRET_KEY")

if not app.secret_key:
    raise RuntimeError("SECRET_KEY is not configured.")


ALLOWED_EXTENSIONS = {"pdf", "docx", "pptx"}


ALLOWED_OFFER_LETTER_EXTENSIONS = {"pdf", "doc", "docx"}

REPORT_CATEGORIES = (
    "Internship issue",
    "Academic or supervision concern",
    "Safety or wellbeing",
    "System or account issue",
    "Other"
)

REPORT_STATUSES = ("Open", "In Progress", "Resolved")


app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def allowed_report_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() == "docx"
    )


def allowed_offer_letter_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_OFFER_LETTER_EXTENSIONS
    )


def ensure_faculty_exists(cursor, faculty_name):
    cursor.execute(
        """
        INSERT INTO faculties (faculty_name)
        VALUES (%s)
        ON DUPLICATE KEY UPDATE faculty_name = VALUES(faculty_name)
        """,
        (faculty_name,)
    )


CA_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "isrgrootx1.pem"
)


_db_pool = None
_db_pool_lock = Lock()

def get_db_connection():
    global _db_pool

    if _db_pool is None:
        with _db_pool_lock:
            if _db_pool is None:
                start = time.perf_counter()

                _db_pool = MySQLConnectionPool(
                    pool_name="internship_demo_pool",
                    pool_size=5,
                    pool_reset_session=False,
                    host=os.getenv("DB_HOST"),
                    port=4000,
                    user=os.getenv("DB_USER"),
                    password=os.getenv("DB_PASSWORD"),
                    database=os.getenv("DB_NAME"),
                    ssl_ca=CA_PATH,
                    ssl_verify_cert=True,
                    ssl_verify_identity=True
                )

                elapsed = time.perf_counter() - start

                app.logger.warning(
                    "DATABASE POOL INITIALIZATION TIME: %.3f seconds",
                    elapsed
                )

    start = time.perf_counter()
    connection = _db_pool.get_connection()

    # Clear any previous uncommitted transaction
    connection.rollback()

    elapsed = time.perf_counter() - start

    app.logger.warning(
        "DATABASE CONNECTION CHECKOUT TIME: %.3f seconds",
        elapsed
    )

    return connection


def fetch_faculty_options():
    connection = get_db_connection()
    cursor = None

    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT faculty_id, faculty_name FROM faculties ORDER BY faculty_name"
        )
        return cursor.fetchall()
    finally:
        if cursor:
            cursor.close()

        connection.close()


def connect_email_service():
    username = os.getenv("MAIL_USERNAME", "").strip()
    password = os.getenv("MAIL_PASSWORD", "")
    sender = os.getenv("MAIL_FROM", username).strip()
    server = os.getenv("MAIL_SERVER", "smtp.gmail.com").strip()
    port_value = os.getenv("MAIL_PORT", "587").strip()

    if not username or not password or not sender:
        raise RuntimeError(
            "MAIL_USERNAME and MAIL_PASSWORD must be configured."
        )

    try:
        port = int(port_value)
    except ValueError as error:
        raise RuntimeError("MAIL_PORT must be a valid integer.") from error

    if not 1 <= port <= 65535:
        raise RuntimeError("MAIL_PORT is outside the valid port range.")

    smtp = smtplib.SMTP(server, port, timeout=20)

    try:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        smtp.login(username, password)
    except (smtplib.SMTPException, OSError):
        smtp.close()
        raise

    return smtp, sender


def send_temporary_password_email(smtp, sender, recipient, name, password):
    message = EmailMessage()
    message["Subject"] = "Your temporary Internship System password"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"""Hello {name},

Your Internship Information and Progress Tracking System account is ready.

Temporary password: {password}

For your security, you must change this password after your first login.
"""
    )
    smtp.send_message(message)


# Login page
@app.route("/")
def home():
    return render_template("login.html")



# Login validation
@app.route("/login", methods=["POST"])
def login():
    email = request.form.get("email")
    password = request.form.get("password")

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM users WHERE email = %s",
            (email,)
        )

        user = cursor.fetchone()

        if user and check_password_hash(user["password_hash"], password):

            session["user_id"] = user["user_id"]
            session["email"] = user["email"]
            session["role"] = user["role"]
            session["must_change_password"] = bool(
                user["must_change_password"]
            )

            if user["must_change_password"]:
                return redirect(url_for("change_password"))

            if user["role"] == "Admin":
                return redirect(url_for("admin_dashboard"))

            elif user["role"] == "Lecturer":
                return redirect(url_for("lecturer_dashboard"))

            elif user["role"] == "Student":
                return redirect(url_for("student_dashboard"))

        return render_template(
            "login.html",
            error="Invalid email or password."
        )

    except mysql.connector.Error as error:
        app.logger.exception("LOGIN DATABASE ERROR")
        return "Database error. Please try again later.", 500

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Force users to change their temporary password
@app.before_request
def require_password_change():

    if session.get("must_change_password"):

        allowed_endpoints = [
            "change_password",
            "logout",
            "static"
        ]

        if request.endpoint not in allowed_endpoints:
            return redirect(url_for("change_password"))


# Change Password
@app.route("/change-password", methods=["GET", "POST"])
def change_password():

    if not session.get("user_id"):
        return redirect(url_for("home"))

    if request.method == "POST":

        new_password = request.form.get("new_password", "").strip()
        confirm_password = request.form.get(
            "confirm_password", ""
        ).strip()

        if not new_password or not confirm_password:
            return render_template(
                "change_password.html",
                error="Please fill in all fields."
            )

        elif new_password != confirm_password:
            return render_template(
                "change_password.html",
                error="Passwords do not match."
            )

        connection = None
        cursor = None

        try:
            connection = get_db_connection()
            cursor = connection.cursor()

            password_hash = generate_password_hash(new_password)

            cursor.execute(
                """
                UPDATE users
                SET password_hash = %s,
                    must_change_password = FALSE
                WHERE user_id = %s
                """,
                (password_hash, session["user_id"])
            )

            connection.commit()

            session["must_change_password"] = False

            flash("Password changed successfully.", "success")

            if session.get("role") == "Admin":
                return redirect(url_for("admin_dashboard"))

            elif session.get("role") == "Lecturer":
                return redirect(url_for("lecturer_dashboard"))

            elif session.get("role") == "Student":
                return redirect(url_for("student_dashboard"))

            return redirect(url_for("home"))

        except mysql.connector.Error as error:

            if connection:
                connection.rollback()

            return render_template(
                "change_password.html",
                error="Unable to change password. Please try again."
            )

        finally:
            if cursor:
                cursor.close()

            if connection:
                connection.close()

    return render_template("change_password.html")


@app.route("/admin-dashboard")
def admin_dashboard():
    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    return render_template(
        "admin_dashboard.html",
        email=session.get("email")
    )


# Manage Internship Opportunities and Documents
@app.route("/admin/opportunities", methods=["GET", "POST"])
def manage_opportunities():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":

            action = request.form.get("action")

            # Add Internship Opportunity
            if action == "add_opportunity":

                company_name = request.form.get(
                    "company_name", ""
                ).strip()

                position = request.form.get("position", "").strip()
                description = request.form.get("description", "").strip()
                contact_information = request.form.get(
                    "contact_information", ""
                ).strip()

                if not company_name or not position:
                    flash(
                        "Company Name and Position are required.",
                        "error"
                    )
                else:
                    cursor.execute(
                        """
                        INSERT INTO internship_opportunities
                        (company_name, position, description,
                         contact_information)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            company_name,
                            position,
                            description,
                            contact_information
                        )
                    )

                    connection.commit()
                    flash(
                        "Internship opportunity added successfully.",
                        "success"
                    )

                    return redirect(url_for("manage_opportunities"))

            # Upload Internship Document
            elif action == "upload_document":

                document = request.files.get("document")
                document_type = request.form.get("document_type")
                opportunity_id = request.form.get("opportunity_id")

                if not document or document.filename == "":
                    flash("Please select a document.", "error")

                elif not allowed_file(document.filename):
                    flash(
                        "Only PDF, DOCX and PPTX files are allowed.",
                        "error"
                    )

                elif document_type not in [
                    "General", "Opportunity-specific"
                ]:
                    flash("Invalid document type.", "error")

                else:
                    original_filename = os.path.basename(
                        document.filename.replace("\\", "/")
                    )

                    safe_filename = secure_filename(original_filename)

                    if not original_filename or not safe_filename:
                        flash("Invalid filename.", "error")

                    else:
                        if document_type == "Opportunity-specific":

                            if not opportunity_id:
                                flash(
                                    "Please select an internship opportunity.",
                                    "error"
                                )
                                return redirect(
                                    url_for("manage_opportunities")
                                )

                            cursor.execute(
                                """
                                SELECT opportunity_id
                                FROM internship_opportunities
                                WHERE opportunity_id = %s
                                """,
                                (opportunity_id,)
                            )

                            if not cursor.fetchone():
                                flash(
                                    "Internship opportunity not found.",
                                    "error"
                                )
                                return redirect(
                                    url_for("manage_opportunities")
                                )

                        else:
                            opportunity_id = None

                        unique_filename = (
                            secrets.token_hex(8)
                            + "_"
                            + safe_filename
                        )

                        file_data = document.read()

                        cursor.execute(
                            """
                            INSERT INTO internship_documents
                            (opportunity_id, document_name,
                            file_path, document_type, file_data)
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                opportunity_id,
                                original_filename,
                                unique_filename,
                                document_type,
                                file_data
                            )
                        )

                        connection.commit()

                        flash(
                            "Document uploaded successfully.",
                            "success"
                        )

                        return redirect(
                            url_for("manage_opportunities")
                        )

        # Get all internship opportunities
        cursor.execute(
            """
            SELECT *
            FROM internship_opportunities
            ORDER BY opportunity_id DESC
            """
        )

        opportunities = cursor.fetchall()

        # Get all internship documents
        cursor.execute(
            """
            SELECT
                document_id,
                document_name,
                document_type,
                opportunity_id
            FROM internship_documents
            ORDER BY document_id DESC
            """
        )

        documents = cursor.fetchall()

        return render_template(
            "opportunities.html",
            opportunities=opportunities,
            documents=documents
        )

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        flash(f"Database error: {error}", "error")
        return redirect(url_for("manage_opportunities"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Edit Internship Opportunity
@app.route("/admin/opportunities/<int:opportunity_id>/edit",
           methods=["GET", "POST"])
def edit_opportunity(opportunity_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":

            company_name = request.form.get("company_name", "").strip()
            position = request.form.get("position", "").strip()
            description = request.form.get("description", "").strip()
            contact_information = request.form.get(
                "contact_information", ""
            ).strip()

            if not company_name or not position:
                flash("Company Name and Position are required.", "error")
            else:
                cursor.execute(
                    """
                    UPDATE internship_opportunities
                    SET company_name = %s,
                        position = %s,
                        description = %s,
                        contact_information = %s
                    WHERE opportunity_id = %s
                    """,
                    (
                        company_name,
                        position,
                        description,
                        contact_information,
                        opportunity_id
                    )
                )

                connection.commit()
                flash("Internship opportunity updated successfully.", "success")

                return redirect(url_for("manage_opportunities"))

        cursor.execute(
            """
            SELECT * FROM internship_opportunities
            WHERE opportunity_id = %s
            """,
            (opportunity_id,)
        )

        opportunity = cursor.fetchone()

        if not opportunity:
            flash("Internship opportunity not found.", "error")
            return redirect(url_for("manage_opportunities"))

        return render_template(
            "edit_opportunity.html",
            opportunity=opportunity
        )

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        flash(f"Database error: {error}", "error")
        return redirect(url_for("manage_opportunities"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Delete Internship Opportunity
@app.route("/admin/opportunities/<int:opportunity_id>/delete",
           methods=["POST"])
def delete_opportunity(opportunity_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        # Check whether this opportunity has related documents
        cursor.execute(
            """
            SELECT COUNT(*)
            FROM internship_documents
            WHERE opportunity_id = %s
            """,
            (opportunity_id,)
        )

        document_count = cursor.fetchone()[0]

        if document_count > 0:
            flash(
                "Please delete all related documents before "
                "deleting this internship opportunity.",
                "error"
            )

        else:
            # Delete opportunity if no related documents exist
            cursor.execute(
                """
                DELETE FROM internship_opportunities
                WHERE opportunity_id = %s
                """,
                (opportunity_id,)
            )

            connection.commit()

            if cursor.rowcount > 0:
                flash(
                    "Internship opportunity deleted successfully.",
                    "success"
                )
            else:
                flash("Internship opportunity not found.", "error")

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        flash(f"Unable to delete this opportunity: {error}", "error")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_opportunities"))


# Redirect old Documents page to combined Internship page
@app.route("/admin/documents")
def manage_documents():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    return redirect(url_for("manage_opportunities"))


# Download Internship Document
@app.route("/admin/documents/<int:document_id>/download")
def download_internship_document(document_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT document_name, file_path, file_data
            FROM internship_documents
            WHERE document_id = %s
            """,
            (document_id,)
        )

        document = cursor.fetchone()

        if not document:
            flash("Document not found.", "error")
            return redirect(url_for("manage_opportunities"))

        if not document["file_data"]:
            flash("File data not found. Please upload the document again.", "error")
            return redirect(url_for("manage_opportunities"))

        return send_file(
            BytesIO(document["file_data"]),
            as_attachment=True,
            download_name=document["document_name"]
        )

    except (mysql.connector.Error, OSError) as error:
        flash(f"Unable to download document: {error}", "error")
        return redirect(url_for("manage_opportunities"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Manage Weekly Training Records - Student
@app.route("/student/weekly-records", methods=["GET", "POST"])
def manage_weekly_records():

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Find the student's internship record
        cursor.execute(
            """
            SELECT ir.internship_id
            FROM internship_records ir
            JOIN students s
            ON ir.student_id = s.student_id
            WHERE s.user_id = %s
            """,
            (session.get("user_id"),)
        )

        internship = cursor.fetchone()

        if not internship:
            flash(
                "Please add your internship information first.",
                "error"
            )
            return redirect(
                url_for("manage_student_internship")
            )

        internship_id = internship["internship_id"]

        # Upload or replace weekly report
        if request.method == "POST":

            week_number = request.form.get("week_number", type=int)
            report = request.files.get("report")

            if not week_number or week_number < 1 or week_number > 12:
                flash("Please select a valid week (1–12).", "error")

            elif not report or report.filename == "":
                flash("Please select a report file.", "error")

            elif not allowed_report_file(report.filename):
                flash("Only DOCX files are allowed.", "error")

            else:

                original_filename = os.path.basename(
                    report.filename.replace("\\", "/")
                )

                safe_filename = secure_filename(original_filename)

                if not original_filename or not safe_filename:
                    flash("Invalid filename.", "error")

                else:

                    # Check existing report for this week
                    cursor.execute(
                        """
                        SELECT report_id
                        FROM weekly_training_records
                        WHERE internship_id = %s
                        AND week_number = %s
                        """,
                        (internship_id, week_number)
                    )

                    existing_report = cursor.fetchone()

                    # Generate a unique filename
                    unique_filename = (
                        secrets.token_hex(8) + "_" + safe_filename
                    )

                    file_data = report.read()

                    if existing_report:

                        # Replace existing report
                        cursor.execute(
                            """
                            UPDATE weekly_training_records
                            SET file_path = %s,
                                original_filename = %s,
                                file_data = %s,
                                upload_date = CURRENT_TIMESTAMP
                            WHERE report_id = %s
                            """,
                            (
                                unique_filename,
                                original_filename,
                                file_data,
                                existing_report["report_id"]
                            )
                        )

                    else:

                        # Add new weekly report
                        cursor.execute(
                            """
                            INSERT INTO weekly_training_records
                            (internship_id, week_number, file_path, original_filename, file_data)
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                internship_id,
                                week_number,
                                unique_filename,
                                original_filename,
                                file_data
                            )
                        )

                    connection.commit()

                    flash(
                        f"Week {week_number} report uploaded successfully.",
                        "success"
                    )

                    return redirect(
                        url_for("manage_weekly_records")
                    )

        # Get uploaded reports
        cursor.execute(
            """
            SELECT report_id, week_number, file_path, upload_date
            FROM weekly_training_records
            WHERE internship_id = %s
            ORDER BY week_number
            """,
            (internship_id,)
        )

        reports = cursor.fetchall()

        return render_template(
            "weekly_training_records.html",
            reports=reports
        )

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        flash(f"Database error: {error}", "error")
        return redirect(url_for("student_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Download Weekly Training Report - Student
@app.route("/student/weekly-records/<int:report_id>/download")
def download_weekly_report(report_id):

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT w.file_path, w.week_number, w.original_filename, w.file_data
            FROM weekly_training_records w
            JOIN internship_records ir
            ON w.internship_id = ir.internship_id
            JOIN students s
            ON ir.student_id = s.student_id
            WHERE w.report_id = %s
            AND s.user_id = %s
            """,
            (report_id, session.get("user_id"))
        )

        report = cursor.fetchone()

        if not report:
            flash("Report not found.", "error")
            return redirect(url_for("manage_weekly_records"))

        if not report["file_data"]:
            flash("Report file data not found. Please upload it again.", "error")
            return redirect(url_for("manage_weekly_records"))

        return send_file(
            BytesIO(report["file_data"]),
            as_attachment=True,
            download_name=report["original_filename"]
        )

    except (mysql.connector.Error, OSError) as error:

        flash(f"Unable to download report: {error}", "error")
        return redirect(url_for("manage_weekly_records"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Delete Weekly Training Report - Student
@app.route(
    "/student/weekly-records/delete/<int:report_id>",
    methods=["POST"]
)
def delete_weekly_report(report_id):

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Check report ownership
        cursor.execute(
            """
            SELECT
                wtr.report_id,
                wtr.internship_id,
                wtr.week_number,
                wtr.file_path,
                s.user_id
            FROM weekly_training_records wtr
            JOIN internship_records ir
                ON wtr.internship_id = ir.internship_id
            JOIN students s
                ON ir.student_id = s.student_id
            WHERE wtr.report_id = %s
            AND s.user_id = %s
            """,
            (report_id, session.get("user_id"))
        )

        app.logger.warning(
            "DELETE REPORT CHECK | report_id=%s | user_id=%s",
            report_id,
            session.get("user_id")
        )

        report = cursor.fetchone()

        app.logger.warning(
            "DELETE REPORT RESULT | report=%s",
            report
        )

        if not report:
            flash("Weekly report not found.", "error")
            return redirect(url_for("manage_weekly_records"))

        # Delete report from database
        cursor.execute(
            """
            DELETE FROM weekly_training_records
            WHERE report_id = %s
            AND internship_id = %s
            """,
            (
                report_id,
                report["internship_id"]
            )
        )

        connection.commit()

        app.logger.warning(
            "DELETE REPORT SUCCESS | report_id=%s | rows_deleted=%s",
            report_id,
            cursor.rowcount
        )

        flash(
            "Weekly report deleted successfully.",
            "success"
        )

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        app.logger.exception(
            "DELETE WEEKLY REPORT DATABASE ERROR"
        )

        flash(
            f"Database error: {error}",
            "error"
        )

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_weekly_records"))


# Delete Internship Document
@app.route(
    "/admin/documents/<int:document_id>/delete",
    methods=["POST"]
)
def delete_internship_document(document_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute(
            """
            DELETE FROM internship_documents
            WHERE document_id = %s
            """,
            (document_id,)
        )

        connection.commit()

        if cursor.rowcount > 0:
            flash(
                "Document deleted successfully.",
                "success"
            )
        else:
            flash("Document not found.", "error")

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        app.logger.exception(
            "DELETE INTERNSHIP DOCUMENT DATABASE ERROR"
        )

        flash(
            "Unable to delete document. Please try again.",
            "error"
        )

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_opportunities"))


# Lecturer Dashboard
@app.route("/lecturer-dashboard")
def lecturer_dashboard():
    if session.get("role") != "Lecturer":
        return redirect(url_for("home"))

    return render_template("lecturer_dashboard.html")


# Monitor Students' Internship Progress - Lecturer
@app.route("/lecturer/progress")
def lecturer_progress():

    if session.get("role") != "Lecturer":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Find the logged-in lecturer ID
        cursor.execute(
            """
            SELECT lecturer_id
            FROM lecturers
            WHERE user_id = %s
            """,
            (session.get("user_id"),)
        )

        lecturer = cursor.fetchone()

        if not lecturer:
            flash("Lecturer information not found.", "error")
            return redirect(url_for("lecturer_dashboard"))

        lecturer_id = lecturer["lecturer_id"]

        # Get assigned students and their weekly reports
        cursor.execute(
            """
            SELECT
                s.student_id,
                s.student_number,
                s.student_name,
                s.faculty,
                s.programme,
                ir.internship_id,
                ir.company_name,
                ir.contact_number,
                ir.company_location,
                ir.start_date,
                ir.end_date,
                ir.offer_letter_path,
                ir.offer_letter_name,
                w.report_id,
                w.week_number,
                w.upload_date
            FROM lecturer_assignments la
            JOIN students s
                ON la.faculty = s.faculty
                AND la.programme_level =
                    CASE
                        WHEN s.programme LIKE '%Diploma%' THEN 'Diploma'
                        WHEN s.programme LIKE '%Degree%' THEN 'Degree'
                    END
            LEFT JOIN internship_records ir
                ON s.student_id = ir.student_id
            LEFT JOIN weekly_training_records w
                ON ir.internship_id = w.internship_id
            WHERE la.lecturer_id = %s
            ORDER BY s.student_number, w.week_number
            """,
            (lecturer_id,)
        )

        rows = cursor.fetchall()

        # Group weekly reports under each student
        student_data = {}

        for row in rows:

            student_id = row["student_id"]

            if student_id not in student_data:
                student_data[student_id] = {
                    "student_id": student_id,
                    "student_number": row["student_number"],
                    "student_name": row["student_name"],
                    "faculty": row["faculty"],
                    "programme": row["programme"],
                    "company_name": row["company_name"],
                    "contact_number": row["contact_number"],
                    "company_location": row["company_location"],
                    "start_date": row["start_date"],
                    "end_date": row["end_date"],
                    "offer_letter_path": row["offer_letter_path"],
                    "offer_letter_name": row["offer_letter_name"],
                    "weeks": {}
                }

            if row["report_id"]:
                student_data[student_id]["weeks"][row["week_number"]] = {
                    "report_id": row["report_id"],
                    "upload_date": row["upload_date"]
                }

        for student in student_data.values():
            student["supporting_documents"] = []

        student_ids = list(student_data)
        if student_ids:
            placeholders = ", ".join(["%s"] * len(student_ids))
            cursor.execute(
                f"""
                SELECT student_id, document_id, original_filename
                FROM student_supporting_documents
                WHERE student_id IN ({placeholders})
                ORDER BY uploaded_at DESC, document_id DESC
                """,
                tuple(student_ids)
            )

            for document in cursor.fetchall():
                student_data[document["student_id"]][
                    "supporting_documents"
                ].append(document)

        # Generate Week 1 to Week 12 status
        students = []

        for student in student_data.values():

            weekly_status = []

            for week in range(1, 13):

                report = student["weeks"].get(week)

                weekly_status.append({
                    "week_number": week,
                    "report_id": report["report_id"] if report else None,
                    "upload_date": report["upload_date"] if report else None
                })

            student["weeks"] = weekly_status

            student["uploaded_count"] = sum(
                1 for week in weekly_status if week["report_id"]
            )

            student["progress_percentage"] = int(
                student["uploaded_count"] * 100 / 12
            )

            students.append(student)

        return render_template(
            "lecturer_progress.html",
            students=students
        )

    except mysql.connector.Error as error:

        flash(f"Unable to load internship progress: {error}", "error")
        return redirect(url_for("lecturer_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Download Student Weekly Report - Lecturer
@app.route("/lecturer/weekly-records/<int:report_id>/download")
def lecturer_download_report(report_id):

    if session.get("role") != "Lecturer":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT w.file_path, w.original_filename, w.file_data
            FROM weekly_training_records w
            JOIN internship_records ir
                ON w.internship_id = ir.internship_id
            JOIN students s
                ON ir.student_id = s.student_id
            JOIN lecturers l
                ON l.user_id = %s
            JOIN lecturer_assignments la
                ON la.lecturer_id = l.lecturer_id
                AND la.faculty = s.faculty
                AND la.programme_level =
                    CASE
                        WHEN s.programme LIKE '%Diploma%' THEN 'Diploma'
                        WHEN s.programme LIKE '%Degree%' THEN 'Degree'
                    END
            WHERE w.report_id = %s
            """,
            (session.get("user_id"), report_id)
        )

        report = cursor.fetchone()

        if not report:
            flash("Report not found or you do not have permission to access it.", "error")
            return redirect(url_for("lecturer_progress"))

        if not report["file_data"]:
            flash("Report file data not found. Please ask the student to upload it again.", "error")
            return redirect(url_for("lecturer_progress"))

        return send_file(
            BytesIO(report["file_data"]),
            as_attachment=True,
            download_name=report["original_filename"]
        )

    except mysql.connector.Error as error:

        flash(f"Unable to download report: {error}", "error")
        return redirect(url_for("lecturer_progress"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Download Offer Letter - Lecturer
@app.route("/lecturer/offer-letter/<int:student_id>/download")
def lecturer_download_offer_letter(student_id):

    if session.get("role") != "Lecturer":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                ir.offer_letter_path,
                ir.offer_letter_name,
                ir.offer_letter_data
            FROM internship_records ir
            JOIN students s
                ON ir.student_id = s.student_id
            JOIN lecturers l
                ON l.user_id = %s
            JOIN lecturer_assignments la
                ON la.lecturer_id = l.lecturer_id
                AND la.faculty = s.faculty
                AND la.programme_level =
                    CASE
                        WHEN s.programme LIKE '%Diploma%' THEN 'Diploma'
                        WHEN s.programme LIKE '%Degree%' THEN 'Degree'
                    END
            WHERE s.student_id = %s
            """,
            (session.get("user_id"), student_id)
        )

        document = cursor.fetchone()

        if not document or not document["offer_letter_path"]:
            flash(
                "Offer Letter not found or you do not have permission.",
                "error"
            )
            return redirect(url_for("lecturer_progress"))

        if not document["offer_letter_data"]:
            flash(
                "Offer Letter file data not found. Please ask the student to upload it again.",
                "error"
            )
            return redirect(url_for("lecturer_progress"))

        return send_file(
            BytesIO(document["offer_letter_data"]),
            as_attachment=True,
            download_name=document["offer_letter_name"]
        )

    except (mysql.connector.Error, OSError) as error:
        flash("Unable to download Offer Letter.", "error")
        return redirect(url_for("lecturer_progress"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


@app.route(
    "/lecturer/supporting-documents/<int:document_id>/download"
)
def lecturer_download_supporting_document(document_id):

    if session.get("role") != "Lecturer":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT d.original_filename, d.file_data
            FROM student_supporting_documents d
            JOIN students s ON s.student_id = d.student_id
            JOIN lecturers l ON l.user_id = %s
            JOIN lecturer_assignments la
                ON la.lecturer_id = l.lecturer_id
                AND la.faculty = s.faculty
                AND la.programme_level =
                    CASE
                        WHEN s.programme LIKE '%Diploma%' THEN 'Diploma'
                        WHEN s.programme LIKE '%Degree%' THEN 'Degree'
                    END
            WHERE d.document_id = %s
            """,
            (session.get("user_id"), document_id)
        )
        document = cursor.fetchone()

        if not document:
            flash(
                "Supporting document not found or you do not have permission.",
                "error"
            )
            return redirect(url_for("lecturer_progress"))

        return send_file(
            BytesIO(document["file_data"]),
            as_attachment=True,
            download_name=document["original_filename"]
        )

    except (mysql.connector.Error, OSError):
        app.logger.exception("Unable to download lecturer supporting document.")
        flash("Unable to download the supporting document.", "error")
        return redirect(url_for("lecturer_progress"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Manage Internship Information - Student
@app.route("/student/internship-information", methods=["GET", "POST"])
def manage_student_internship():

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT student_id
            FROM students
            WHERE user_id = %s
            """,
            (session.get("user_id"),)
        )

        student = cursor.fetchone()

        if not student:
            flash("Student information not found.", "error")
            return redirect(url_for("student_dashboard"))

        student_id = student["student_id"]

        if request.method == "POST":

            company_name = request.form.get("company_name", "").strip()
            contact_number = request.form.get("contact_number", "").strip()
            company_location = request.form.get("company_location", "").strip()
            start_date = request.form.get("start_date")
            end_date = request.form.get("end_date")
            offer_letter = request.files.get("offer_letter")
            supporting_files = [
                uploaded_file
                for uploaded_file in request.files.getlist(
                    "supporting_documents"
                )
                if uploaded_file and uploaded_file.filename
                and uploaded_file.filename.strip()
            ]

            if not all([
                company_name,
                contact_number,
                company_location,
                start_date,
                end_date
            ]):
                flash("Please fill in all fields.", "error")

            elif end_date < start_date:
                flash("End Date cannot be earlier than Start Date.", "error")

            elif (
                offer_letter
                and offer_letter.filename != ""
                and not allowed_offer_letter_file(offer_letter.filename)
            ):
                flash("Only PDF, DOC and DOCX files are allowed.", "error")

            elif any(
                not allowed_offer_letter_file(
                    os.path.basename(
                        uploaded_file.filename.replace("\\", "/")
                    )
                )
                for uploaded_file in supporting_files
            ):
                flash(
                    "Supporting documents must be PDF, DOC or DOCX files.",
                    "error"
                )

            else:
                prepared_supporting_documents = []
                for uploaded_file in supporting_files:
                    original_filename = os.path.basename(
                        uploaded_file.filename.replace("\\", "/")
                    )

                    if (
                        not secure_filename(original_filename)
                        or len(original_filename) > 255
                    ):
                        flash("A supporting document has an invalid filename.", "error")
                        return redirect(url_for("manage_student_internship"))

                    file_data = uploaded_file.read()
                    if not file_data:
                        flash("Supporting documents cannot be empty.", "error")
                        return redirect(url_for("manage_student_internship"))

                    prepared_supporting_documents.append(
                        (original_filename, file_data)
                    )

                cursor.execute(
                    """
                    SELECT internship_id, offer_letter_path,
                        offer_letter_name, offer_letter_data
                    FROM internship_records
                    WHERE student_id = %s
                    """,
                    (student_id,)
                )

                existing_record = cursor.fetchone()

                old_filename = (
                    existing_record["offer_letter_path"]
                    if existing_record else None
                )

                offer_letter_path = old_filename
                offer_letter_name = (
                    existing_record["offer_letter_name"]
                    if existing_record else None
                )
                offer_letter_data = (
                    existing_record["offer_letter_data"]
                    if existing_record else None
                )

                # Upload new Offer Letter
                if offer_letter and offer_letter.filename != "":

                    original_filename = os.path.basename(
                        offer_letter.filename.replace("\\", "/")
                    )

                    safe_filename = secure_filename(original_filename)

                    if not safe_filename:
                        flash("Invalid Offer Letter filename.", "error")
                        return redirect(
                            url_for("manage_student_internship")
                        )

                    unique_filename = (
                        secrets.token_hex(8) + "_" + safe_filename
                    )

                    offer_letter_data = offer_letter.read()

                    offer_letter_path = unique_filename
                    offer_letter_name = original_filename

                if existing_record:

                    cursor.execute(
                        """
                        UPDATE internship_records
                        SET company_name = %s,
                            contact_number = %s,
                            company_location = %s,
                            start_date = %s,
                            end_date = %s,
                            offer_letter_path = %s,
                            offer_letter_name = %s,
                            offer_letter_data = %s
                            WHERE student_id = %s
                        """,
                        (
                            company_name,
                            contact_number,
                            company_location,
                            start_date,
                            end_date,
                            offer_letter_path,
                            offer_letter_name,
                            offer_letter_data,
                            student_id
                        )
                    )

                    success_message = (
                        "Internship information updated successfully."
                    )

                else:

                    cursor.execute(
                        """
                        INSERT INTO internship_records
                        (student_id, company_name, contact_number,
                        company_location, start_date, end_date,
                        offer_letter_path, offer_letter_name, offer_letter_data)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            student_id,
                            company_name,
                            contact_number,
                            company_location,
                            start_date,
                            end_date,
                            offer_letter_path,
                            offer_letter_name,
                            offer_letter_data
                        )
                    )

                    success_message = (
                        "Internship information added successfully."
                    )

                for original_filename, file_data in prepared_supporting_documents:
                    cursor.execute(
                        """
                        INSERT INTO student_supporting_documents
                            (student_id, original_filename, file_data)
                        VALUES (%s, %s, %s)
                        """,
                        (student_id, original_filename, file_data)
                    )

                connection.commit()

                flash(success_message, "success")
                return redirect(url_for("manage_student_internship"))

        cursor.execute(
            """
            SELECT company_name, contact_number, company_location,
                start_date, end_date, offer_letter_path, offer_letter_name
            FROM internship_records
            WHERE student_id = %s
            """,
            (student_id,)
        )

        internship = cursor.fetchone()

        cursor.execute(
            """
            SELECT document_id, original_filename, uploaded_at
            FROM student_supporting_documents
            WHERE student_id = %s
            ORDER BY uploaded_at DESC, document_id DESC
            """,
            (student_id,)
        )
        supporting_documents = cursor.fetchall()

        return render_template(
            "student_internship_information.html",
            internship=internship,
            supporting_documents=supporting_documents
        )

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        app.logger.error(
            "Failed to save internship information: %s", error
        )

        flash(
            "Failed to save internship information. Please try again.",
            "error"
        )

        return redirect(url_for("manage_student_internship"))

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Download Offer Letter - Student
@app.route("/student/offer-letter/download")
def download_offer_letter():

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                ir.offer_letter_path,
                ir.offer_letter_name,
                ir.offer_letter_data
            FROM internship_records ir
            JOIN students s
                ON ir.student_id = s.student_id
            WHERE s.user_id = %s
            """,
            (session.get("user_id"),)
        )

        document = cursor.fetchone()

        if not document or not document["offer_letter_path"]:
            flash("Offer Letter not found.", "error")
            return redirect(url_for("manage_student_internship"))

        if not document["offer_letter_data"]:
            flash("Offer Letter file data not found. Please upload it again.", "error")
            return redirect(url_for("manage_student_internship"))

        return send_file(
            BytesIO(document["offer_letter_data"]),
            as_attachment=True,
            download_name=document["offer_letter_name"]
        )

    except (mysql.connector.Error, OSError) as error:

        flash("Unable to download Offer Letter.", "error")
        return redirect(url_for("manage_student_internship"))

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Delete Offer Letter - Student
@app.route("/student/offer-letter/delete", methods=["POST"])
def delete_offer_letter():

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT ir.offer_letter_path
            FROM internship_records ir
            JOIN students s ON ir.student_id = s.student_id
            WHERE s.user_id = %s
            """,
            (session.get("user_id"),)
        )

        document = cursor.fetchone()

        if not document or not document["offer_letter_path"]:
            flash("Offer Letter not found.", "error")
            return redirect(url_for("manage_student_internship"))

        cursor.execute(
            """
            UPDATE internship_records
            SET offer_letter_path = NULL,
                offer_letter_name = NULL,
                offer_letter_data = NULL
            WHERE student_id = (
                SELECT student_id
                FROM students
                WHERE user_id = %s
            )
            """,
            (session.get("user_id"),)
        )

        connection.commit()

        flash("Offer Letter deleted successfully.", "success")

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        flash("Unable to delete Offer Letter.", "error")

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_student_internship"))


@app.route(
    "/student/supporting-documents/<int:document_id>/download"
)
def download_supporting_document(document_id):

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT d.original_filename, d.file_data
            FROM student_supporting_documents d
            JOIN students s ON s.student_id = d.student_id
            WHERE d.document_id = %s AND s.user_id = %s
            """,
            (document_id, session.get("user_id"))
        )
        document = cursor.fetchone()

        if not document:
            flash("Supporting document not found.", "error")
            return redirect(url_for("manage_student_internship"))

        return send_file(
            BytesIO(document["file_data"]),
            as_attachment=True,
            download_name=document["original_filename"]
        )

    except (mysql.connector.Error, OSError):
        app.logger.exception("Unable to download student supporting document.")
        flash("Unable to download the supporting document.", "error")
        return redirect(url_for("manage_student_internship"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


@app.route(
    "/student/supporting-documents/<int:document_id>/delete",
    methods=["POST"]
)
def delete_supporting_document(document_id):

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT d.document_id
            FROM student_supporting_documents d
            JOIN students s ON s.student_id = d.student_id
            WHERE d.document_id = %s AND s.user_id = %s
            """,
            (document_id, session.get("user_id"))
        )
        document = cursor.fetchone()

        if not document:
            flash("Supporting document not found.", "error")
            return redirect(url_for("manage_student_internship"))

        cursor.execute(
            "DELETE FROM student_supporting_documents WHERE document_id = %s",
            (document_id,)
        )
        connection.commit()
        flash("Supporting document deleted successfully.", "success")

    except mysql.connector.Error:
        if connection:
            connection.rollback()

        app.logger.exception("Unable to delete student supporting document.")
        flash("Unable to delete the supporting document.", "error")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_student_internship"))


# Student Dashboard
@app.route("/student-dashboard")
def student_dashboard():
    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    route_start = time.perf_counter()

    try:
        # Database connection
        connection = get_db_connection()

        cursor_start = time.perf_counter()
        cursor = connection.cursor(dictionary=True)
        cursor_elapsed = time.perf_counter() - cursor_start

        # SQL query
        query_start = time.perf_counter()

        cursor.execute(
            """
            SELECT ir.start_date,
                ir.end_date,
                COUNT(DISTINCT w.week_number) AS report_count
            FROM students s
            LEFT JOIN internship_records ir
                ON s.student_id = ir.student_id
            LEFT JOIN weekly_training_records w
                ON ir.internship_id = w.internship_id
                AND w.week_number BETWEEN 1 AND 12
            WHERE s.user_id = %s
            GROUP BY s.student_id, ir.internship_id,
                    ir.start_date, ir.end_date
            """,
            (session.get("user_id"),)
        )

        rows = cursor.fetchall()

        query_elapsed = time.perf_counter() - query_start

        # Python processing
        processing_start = time.perf_counter()

        internship = rows[0] if rows else None

        report_count = (
            internship["report_count"] if internship else 0
        )

        today = date.today().isoformat()

        processing_elapsed = time.perf_counter() - processing_start

        # Template rendering
        render_start = time.perf_counter()

        response = render_template(
            "student_dashboard.html",
            internship=internship,
            report_count=report_count,
            today=today
        )

        render_elapsed = time.perf_counter() - render_start

        app.logger.warning(
            "STUDENT DASHBOARD TIMING | "
            "Cursor: %.3f s | "
            "SQL: %.3f s | "
            "Python: %.3f s | "
            "Template: %.3f s | "
            "Total: %.3f s",
            cursor_elapsed,
            query_elapsed,
            processing_elapsed,
            render_elapsed,
            time.perf_counter() - route_start
        )

        return response

    except mysql.connector.Error as error:
        app.logger.error("Unable to load progress: %s", error)

        return render_template("student_dashboard.html")

    finally:
        if cursor:
            cursor_start = time.perf_counter()
            cursor.close()
            cursor_elapsed = time.perf_counter() - cursor_start

            app.logger.warning(
                "CURSOR CLOSE TIME: %.3f seconds",
                cursor_elapsed
            )

        if connection:
            connection_start = time.perf_counter()
            connection.close()
            connection_elapsed = time.perf_counter() - connection_start

            app.logger.warning(
                "CONNECTION CLOSE TIME: %.3f seconds",
                connection_elapsed
            )


# View Internship Opportunities and Documents - Student
@app.route("/student/opportunities")
def student_opportunities():

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        # Get internship opportunities
        cursor.execute("""
            SELECT opportunity_id,
                   company_name,
                   position,
                   description,
                   contact_information
            FROM internship_opportunities
            ORDER BY opportunity_id DESC
        """)

        opportunities = cursor.fetchall()

        # Get internship documents
        cursor.execute("""
            SELECT d.document_id,
                   d.document_name,
                   d.document_type,
                   o.company_name,
                   o.position
            FROM internship_documents d
            LEFT JOIN internship_opportunities o
            ON d.opportunity_id = o.opportunity_id
            ORDER BY d.document_id DESC
        """)

        documents = cursor.fetchall()

        return render_template(
            "student_opportunities.html",
            opportunities=opportunities,
            documents=documents
        )

    except mysql.connector.Error as error:
        flash(f"Unable to load internship information: {error}", "error")
        return redirect(url_for("student_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Download Internship Document - Student
@app.route("/student/documents/<int:document_id>/download")
def download_student_document(document_id):

    if session.get("role") != "Student":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute("""
            SELECT document_name, file_path, file_data
            FROM internship_documents
            WHERE document_id = %s
        """, (document_id,))

        document = cursor.fetchone()

        if not document:
            flash("Document not found.", "error")
            return redirect(url_for("student_opportunities"))

        if not document["file_data"]:
            flash("File data not found. Please ask the admin to upload it again.", "error")
            return redirect(url_for("student_opportunities"))

        return send_file(
            BytesIO(document["file_data"]),
            as_attachment=True,
            download_name=document["document_name"]
        )

    except (mysql.connector.Error, OSError, TypeError) as error:
        flash(f"Unable to download document: {error}", "error")
        return redirect(url_for("student_opportunities"))
    
    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Create Student and Lecturer Account
@app.route("/admin/accounts/create", methods=["GET", "POST"])
@app.route("/admin/lecturers/create", methods=["GET", "POST"])
def create_account():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    try:
        faculties = fetch_faculty_options()
    except mysql.connector.Error:
        app.logger.exception("Unable to load faculty options for account creation.")
        flash("Unable to load faculty options. Please try again.", "error")
        return redirect(url_for("manage_accounts"))

    if request.method == "POST":

        role = request.form.get("role", "").strip()
        email = request.form.get("email", "").strip()

        connection = None
        cursor = None
        smtp = None

        # Check selected role
        if role not in ["Student", "Lecturer"]:
            return render_template(
                "create_account.html",
                error="Please select a valid account role.",
                selected_role="Student",
                form_data=request.form,
                faculties=faculties
            )

        # Get role-specific information
        if role == "Student":

            student_number = request.form.get(
                "student_number", ""
            ).strip()

            student_name = request.form.get(
                "student_name", ""
            ).strip()

            faculty = request.form.get(
                "faculty", ""
            ).strip()

            programme = request.form.get(
                "programme", ""
            ).strip()

            if not all([
                student_number,
                student_name,
                email,
                faculty,
                programme
            ]):
                return render_template(
                    "create_account.html",
                    error="Please fill in all fields.",
                    selected_role=role,
                    form_data=request.form,
                    faculties=faculties
                )

        else:

            lecturer_name = request.form.get(
                "lecturer_name", ""
            ).strip()
            lecturer_faculty = (
                request.form.get("lecturer_faculty", "").strip() or None
            )

            if not lecturer_name or not email:
                return render_template(
                    "create_account.html",
                    error="Please fill in all fields.",
                    selected_role=role,
                    form_data=request.form,
                    faculties=faculties
                )

            if lecturer_faculty and lecturer_faculty not in {
                item["faculty_name"] for item in faculties
            }:
                return render_template(
                    "create_account.html",
                    error="Please select a faculty from the list.",
                    selected_role=role,
                    form_data=request.form,
                    faculties=faculties
                )

        try:
            smtp, mail_sender = connect_email_service()
        except (RuntimeError, smtplib.SMTPException, OSError, ValueError):
            app.logger.exception("Email service unavailable during account creation.")
            return render_template(
                "create_account.html",
                error=(
                    "Email service is unavailable. The account was not "
                    "created; check the Gmail SMTP configuration."
                ),
                selected_role=role,
                form_data=request.form,
                faculties=faculties
            )

        try:

            # Generate temporary password
            temporary_password = secrets.token_urlsafe(9)

            # Hash password before saving
            password_hash = generate_password_hash(
                temporary_password
            )

            connection = get_db_connection()
            cursor = connection.cursor()

            # Create login account
            cursor.execute(
                """
                INSERT INTO users
                (email, password_hash, role, must_change_password)
                VALUES (%s, %s, %s, TRUE)
                """,
                (email, password_hash, role)
            )

            user_id = cursor.lastrowid

            # Save Student or Lecturer information
            if role == "Student":

                ensure_faculty_exists(cursor, faculty)

                cursor.execute(
                    """
                    INSERT INTO students
                    (user_id, student_number, student_name,
                     faculty, programme)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        user_id,
                        student_number,
                        student_name,
                        faculty,
                        programme
                    )
                )

                account_name = student_name

            else:

                cursor.execute(
                    """
                    INSERT INTO lecturers
                    (user_id, lecturer_name, faculty)
                    VALUES (%s, %s, %s)
                    """,
                    (user_id, lecturer_name, lecturer_faculty)
                )

                account_name = lecturer_name

            connection.commit()

            try:
                send_temporary_password_email(
                    smtp,
                    mail_sender,
                    email,
                    account_name,
                    temporary_password
                )
                email_sent = True
            except (
                smtplib.SMTPException,
                OSError,
                UnicodeError,
                ValueError
            ):
                app.logger.exception(
                    "Temporary password email failed for %s.",
                    email
                )
                email_sent = False

            return render_template(
                "create_account.html",
                success=True,
                account_role=role,
                account_name=account_name,
                email=email,
                email_sent=email_sent,
                temporary_password=(
                    None if email_sent else temporary_password
                ),
                selected_role=role,
                faculties=faculties
            )

        except mysql.connector.Error as error:

            if connection:
                connection.rollback()

            if error.errno == 1062:
                message = (
                    "This email or student number already exists."
                    if role == "Student"
                    else "This email already exists."
                )
            else:
                message = f"Database error: {error}"

            return render_template(
                "create_account.html",
                error=message,
                selected_role=role,
                form_data=request.form,
                faculties=faculties
            )

        finally:

            if cursor:
                cursor.close()

            if connection:
                connection.close()

            if smtp:
                smtp.close()

    return render_template(
        "create_account.html",
        selected_role="Student",
        faculties=faculties
    )



# Download CSV Template for Bulk Student Accounts
@app.route("/admin/accounts/bulk-template")
def download_student_csv_template():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    csv_content = (
        "student_number,student_name,email,faculty,programme\n"
        "2550100,John Tan,john@email.com,FCIT,Diploma in Computer Science\n"
        "2550101,Mary Lim,mary@email.com,FCIT,Diploma in Computer Science\n"
    )

    return Response(
        csv_content,
        mimetype="text/csv",
        headers={
            "Content-Disposition":
                "attachment; filename=student_accounts_template.csv"
        }
    )


# Bulk Create Student Accounts
@app.route("/admin/accounts/bulk-create", methods=["GET", "POST"])
def bulk_create_students():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    if request.method == "POST":

        csv_file = request.files.get("csv_file")

        if not csv_file or csv_file.filename == "":
            flash("Please select a CSV file.", "error")
            return redirect(url_for("bulk_create_students"))

        if not csv_file.filename.lower().endswith(".csv"):
            flash("Only CSV files are allowed.", "error")
            return redirect(url_for("bulk_create_students"))

        connection = None
        cursor = None
        smtp = None

        created_accounts = []
        skipped_accounts = []

        try:
            content = csv_file.read().decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(content))

            required_columns = [
                "student_number",
                "student_name",
                "email",
                "faculty",
                "programme"
            ]

            if not reader.fieldnames or not all(
                column in reader.fieldnames
                for column in required_columns
            ):
                flash("Invalid CSV format. Please use the provided template.", "error")
                return redirect(url_for("bulk_create_students"))

            try:
                smtp, mail_sender = connect_email_service()
            except (RuntimeError, smtplib.SMTPException, OSError, ValueError):
                app.logger.exception(
                    "Email service unavailable during bulk account creation."
                )
                flash(
                    "Email service is unavailable. No accounts were created; "
                    "check the Gmail SMTP configuration.",
                    "error"
                )
                return redirect(url_for("bulk_create_students"))

            connection = get_db_connection()
            cursor = connection.cursor()

            for row_number, row in enumerate(reader, start=2):

                student_number = (row.get("student_number") or "").strip()
                student_name = (row.get("student_name") or "").strip()
                email = (row.get("email") or "").strip()
                faculty = (row.get("faculty") or "").strip()
                programme = (row.get("programme") or "").strip()

                if not all([
                    student_number,
                    student_name,
                    email,
                    faculty,
                    programme
                ]):
                    skipped_accounts.append({
                        "row": row_number,
                        "reason": "Missing required information."
                    })
                    continue

                try:
                    # Check duplicate email or student number
                    cursor.execute(
                        """
                        SELECT u.user_id
                        FROM users u
                        LEFT JOIN students s ON u.user_id = s.user_id
                        WHERE u.email = %s
                        OR s.student_number = %s
                        """,
                        (email, student_number)
                    )

                    if cursor.fetchone():
                        skipped_accounts.append({
                            "row": row_number,
                            "reason": "Duplicate email or student number."
                        })
                        continue

                    # Generate temporary password
                    temporary_password = secrets.token_urlsafe(9)

                    password_hash = generate_password_hash(
                        temporary_password
                    )

                    # Create login account
                    cursor.execute(
                        """
                        INSERT INTO users
                        (email, password_hash, role, must_change_password)
                        VALUES (%s, %s, 'Student', TRUE)
                        """,
                        (email, password_hash)
                    )

                    user_id = cursor.lastrowid

                    # Create student information
                    ensure_faculty_exists(cursor, faculty)

                    cursor.execute(
                        """
                        INSERT INTO students
                        (user_id, student_number, student_name,
                         faculty, programme)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            user_id,
                            student_number,
                            student_name,
                            faculty,
                            programme
                        )
                    )

                    connection.commit()

                    try:
                        send_temporary_password_email(
                            smtp,
                            mail_sender,
                            email,
                            student_name,
                            temporary_password
                        )
                        email_sent = True
                    except (
                        smtplib.SMTPException,
                        OSError,
                        UnicodeError,
                        ValueError
                    ):
                        app.logger.exception(
                            "Temporary password email failed for %s.",
                            email
                        )
                        email_sent = False

                    created_accounts.append({
                        "student_number": student_number,
                        "student_name": student_name,
                        "email": email,
                        "email_sent": email_sent,
                        "temporary_password": (
                            None if email_sent else temporary_password
                        )
                    })

                except mysql.connector.Error as error:

                    connection.rollback()

                    if error.errno == 1062:
                        reason = "Duplicate email or student number."
                    else:
                        reason = "Database error while creating account."

                    skipped_accounts.append({
                        "row": row_number,
                        "reason": reason
                    })

            return render_template(
                "bulk_create_students.html",
                created_accounts=created_accounts,
                skipped_accounts=skipped_accounts,
                completed=True
            )

        except (mysql.connector.Error, UnicodeDecodeError, csv.Error) as error:

            if connection:
                connection.rollback()

            flash("Unable to process CSV file. Please check the file format.", "error")
            return redirect(url_for("bulk_create_students"))

        finally:

            if cursor:
                cursor.close()

            if connection:
                connection.close()

            if smtp:
                smtp.close()

    return render_template("bulk_create_students.html")


# ==========================================================
# Admin - Manage Accounts
# ==========================================================


@app.route("/admin/accounts")
def manage_accounts():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        # Measure database connection time
        connection = get_db_connection()

        cursor = connection.cursor(dictionary=True)

        # Measure SQL execution and fetch time
        sql_start = time.perf_counter()

        cursor.execute(
            """
            SELECT
                u.user_id,
                u.email,
                u.role,
                s.student_number,
                s.student_name,
                s.faculty,
                s.programme,

                CASE
                    WHEN s.programme LIKE 'Diploma%' THEN 'Diploma'
                    WHEN s.programme LIKE 'Degree%' THEN 'Degree'
                    ELSE 'Other'
                END AS programme_level,

                lecturer_account.lecturer_name,
                lecturer_account.faculty AS lecturer_faculty,

                assigned_lecturer.lecturer_name
                    AS assigned_lecturer_name

            FROM users u

            LEFT JOIN students s
                ON u.user_id = s.user_id

            LEFT JOIN lecturers lecturer_account
                ON u.user_id = lecturer_account.user_id

            LEFT JOIN lecturer_assignments la
                ON la.faculty = s.faculty
                AND la.programme_level =
                    CASE
                        WHEN s.programme LIKE 'Diploma%' THEN 'Diploma'
                        WHEN s.programme LIKE 'Degree%' THEN 'Degree'
                        ELSE NULL
                    END

            LEFT JOIN lecturers assigned_lecturer
                ON la.lecturer_id = assigned_lecturer.lecturer_id

            ORDER BY
                FIELD(u.role, 'Admin', 'Lecturer', 'Student'),
                u.user_id DESC
            """
        )

        accounts = cursor.fetchall()

        sql_elapsed = time.perf_counter() - sql_start

        app.logger.warning(
            "ADMIN ACCOUNTS SQL TIME: %.3f seconds",
            sql_elapsed
        )

        # Measure template rendering time
        render_start = time.perf_counter()

        response = render_template(
            "manage_accounts.html",
            accounts=accounts,
            current_user_id=session.get("user_id")
        )

        render_elapsed = time.perf_counter() - render_start

        app.logger.warning(
            "ADMIN ACCOUNTS TEMPLATE RENDER TIME: %.3f seconds",
            render_elapsed
        )

        return response

    except mysql.connector.Error as error:
        flash(f"Unable to load accounts: {error}", "error")
        return redirect(url_for("admin_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Edit Student, Lecturer or Admin Account
@app.route("/admin/accounts/<int:user_id>/edit", methods=["GET", "POST"])
def edit_account(user_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None
    smtp = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                u.user_id,
                u.email,
                u.role,
                s.student_number,
                s.student_name,
                s.faculty,
                s.programme,
                l.lecturer_name,
                l.faculty AS lecturer_faculty
            FROM users u
            LEFT JOIN students s ON u.user_id = s.user_id
            LEFT JOIN lecturers l ON u.user_id = l.user_id
            WHERE u.user_id = %s
            """,
            (user_id,)
        )

        account = cursor.fetchone()

        if not account:
            flash("Account not found.", "error")
            return redirect(url_for("manage_accounts"))

        cursor.execute(
            "SELECT faculty_id, faculty_name FROM faculties ORDER BY faculty_name"
        )
        faculties = cursor.fetchall()

        if request.method == "POST":

            email = request.form.get("email", "").strip()
            new_password = request.form.get("new_password", "").strip()
            confirm_password = request.form.get(
                "confirm_new_password", ""
            ).strip()

            if not email:
                flash("Email is required.", "error")
                return render_template(
                    "edit_account.html",
                    account=account,
                    faculties=faculties
                )

            if new_password and len(new_password) < 12:
                flash(
                    "Temporary passwords must be at least 12 characters.",
                    "error"
                )
                return render_template(
                    "edit_account.html",
                    account=account,
                    faculties=faculties
                )

            if new_password != confirm_password:
                flash("Password confirmation does not match.", "error")
                return render_template(
                    "edit_account.html",
                    account=account,
                    faculties=faculties
                )

            if new_password:
                try:
                    smtp, mail_sender = connect_email_service()
                except (
                    RuntimeError,
                    smtplib.SMTPException,
                    OSError,
                    ValueError
                ):
                    app.logger.exception(
                        "Email service unavailable during password reset."
                    )
                    flash(
                        "Password was not changed because email service is "
                        "unavailable. Check the Gmail SMTP configuration.",
                        "error"
                    )
                    return render_template(
                        "edit_account.html",
                        account=account,
                        faculties=faculties
                    )

            if account["role"] == "Student":
                student_name = request.form.get("student_name", "").strip()
                student_number = request.form.get("student_number", "").strip()
                faculty = request.form.get("faculty", "").strip()
                programme = request.form.get("programme", "").strip()

                if not all([student_name, student_number, faculty, programme]):
                    flash("Please fill in all fields.", "error")
                    return render_template(
                        "edit_account.html",
                        account=account,
                        faculties=faculties
                    )

                ensure_faculty_exists(cursor, faculty)

                cursor.execute(
                    """
                    UPDATE students
                    SET student_number = %s,
                        student_name = %s,
                        faculty = %s,
                        programme = %s
                    WHERE user_id = %s
                    """,
                    (student_number, student_name, faculty, programme, user_id)
                )

            elif account["role"] == "Lecturer":
                lecturer_name = request.form.get("lecturer_name", "").strip()
                lecturer_faculty = (
                    request.form.get("lecturer_faculty", "").strip() or None
                )

                if not lecturer_name:
                    flash("Lecturer name is required.", "error")
                    return render_template(
                        "edit_account.html",
                        account=account,
                        faculties=faculties
                    )

                if lecturer_faculty and lecturer_faculty not in {
                    item["faculty_name"] for item in faculties
                }:
                    flash("Please select a faculty from the list.", "error")
                    return render_template(
                        "edit_account.html",
                        account=account,
                        faculties=faculties
                    )

                cursor.execute(
                    """
                    UPDATE lecturers
                    SET lecturer_name = %s,
                        faculty = %s
                    WHERE user_id = %s
                    """,
                    (lecturer_name, lecturer_faculty, user_id)
                )

            if new_password:
                cursor.execute(
                    """
                    UPDATE users
                    SET email = %s,
                        password_hash = %s,
                        must_change_password = TRUE
                    WHERE user_id = %s
                    """,
                    (
                        email,
                        generate_password_hash(new_password),
                        user_id
                    )
                )
            else:
                cursor.execute(
                    "UPDATE users SET email = %s WHERE user_id = %s",
                    (email, user_id)
                )

            connection.commit()

            if new_password:
                account_name = (
                    account.get("student_name")
                    or account.get("lecturer_name")
                    or email
                )

                try:
                    send_temporary_password_email(
                        smtp,
                        mail_sender,
                        email,
                        account_name,
                        new_password
                    )
                except (
                    smtplib.SMTPException,
                    OSError,
                    UnicodeError,
                    ValueError
                ):
                    app.logger.exception(
                        "Password reset email failed for %s.",
                        email
                    )
                    flash(
                        "Account password was updated, but the email could "
                        "not be sent. Edit this account to set and email a "
                        "new temporary password.",
                        "error"
                    )
                else:
                    flash(
                        "Account updated and temporary password emailed. "
                        "The user must change it at next login.",
                        "success"
                    )
            else:
                flash("Account updated successfully.", "success")

            return redirect(url_for("manage_accounts"))

        return render_template(
            "edit_account.html",
            account=account,
            faculties=faculties
        )

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        if error.errno == 1062:
            flash("This email or student number already exists.", "error")
        else:
            flash(f"Unable to update account: {error}", "error")

        return redirect(url_for("edit_account", user_id=user_id))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

        if smtp:
            smtp.close()

# Delete Student, Lecturer or another Admin Account
@app.route("/admin/accounts/<int:user_id>/delete", methods=["POST"])
def delete_account(user_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    if user_id == session.get("user_id"):
        flash("You cannot delete the account you are currently using.", "error")
        return redirect(url_for("manage_accounts"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT user_id, role FROM users WHERE user_id = %s",
            (user_id,)
        )
        account = cursor.fetchone()

        if not account:
            flash("Account not found.", "error")
            return redirect(url_for("manage_accounts"))

        if account["role"] == "Student":

            cursor.execute(
                "SELECT student_id FROM students WHERE user_id = %s",
                (user_id,)
            )
            student = cursor.fetchone()

            if student:

                cursor.execute(
                    """
                    DELETE w
                    FROM weekly_training_records w
                    JOIN internship_records ir
                        ON w.internship_id = ir.internship_id
                    WHERE ir.student_id = %s
                    """,
                    (student["student_id"],)
                )

                cursor.execute(
                    "DELETE FROM internship_records WHERE student_id = %s",
                    (student["student_id"],)
                )

                cursor.execute(
                    """
                    DELETE FROM student_supporting_documents
                    WHERE student_id = %s
                    """,
                    (student["student_id"],)
                )

                cursor.execute(
                    "DELETE FROM students WHERE student_id = %s",
                    (student["student_id"],)
                )

        elif account["role"] == "Lecturer":

            cursor.execute(
                "SELECT lecturer_id FROM lecturers WHERE user_id = %s",
                (user_id,)
            )
            lecturer = cursor.fetchone()

            if lecturer:
                cursor.execute(
                    "DELETE FROM lecturer_assignments WHERE lecturer_id = %s",
                    (lecturer["lecturer_id"],)
                )

                cursor.execute(
                    "DELETE FROM lecturers WHERE lecturer_id = %s",
                    (lecturer["lecturer_id"],)
                )

        cursor.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
        connection.commit()

        flash("Account deleted successfully.", "success")

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        flash(f"Unable to delete account: {error}", "error")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_accounts"))


# ==========================================================
# Admin - Manage Lecturer Assignments
# ==========================================================

@app.route("/admin/faculties", methods=["GET", "POST"])
def manage_faculties():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":
            action = request.form.get("action", "").strip()

            if action == "add":
                faculty_name = request.form.get("faculty_name", "").strip()

                if not faculty_name or len(faculty_name) > 255:
                    flash("Faculty name must be between 1 and 255 characters.", "error")
                    return redirect(url_for("manage_faculties"))

                cursor.execute(
                    "SELECT faculty_id FROM faculties WHERE LOWER(faculty_name) = LOWER(%s)",
                    (faculty_name,)
                )
                if cursor.fetchone():
                    flash("That faculty already exists.", "error")
                    return redirect(url_for("manage_faculties"))

                cursor.execute(
                    "INSERT INTO faculties (faculty_name) VALUES (%s)",
                    (faculty_name,)
                )
                connection.commit()
                flash("Faculty added successfully.", "success")

            elif action == "rename":
                faculty_id = request.form.get("faculty_id", type=int)
                faculty_name = request.form.get("faculty_name", "").strip()

                if not faculty_id or not faculty_name or len(faculty_name) > 255:
                    flash("Please enter a valid faculty name.", "error")
                    return redirect(url_for("manage_faculties"))

                cursor.execute(
                    "SELECT faculty_name FROM faculties WHERE faculty_id = %s",
                    (faculty_id,)
                )
                current_faculty = cursor.fetchone()

                if not current_faculty:
                    flash("Faculty not found.", "error")
                    return redirect(url_for("manage_faculties"))

                old_name = current_faculty["faculty_name"]

                cursor.execute(
                    """
                    SELECT faculty_id
                    FROM faculties
                    WHERE LOWER(faculty_name) = LOWER(%s)
                      AND faculty_id <> %s
                    """,
                    (faculty_name, faculty_id)
                )
                if cursor.fetchone():
                    flash("That faculty name is already in use.", "error")
                    return redirect(url_for("manage_faculties"))

                cursor.execute(
                    "UPDATE students SET faculty = %s WHERE faculty = %s",
                    (faculty_name, old_name)
                )
                cursor.execute(
                    "UPDATE lecturer_assignments SET faculty = %s WHERE faculty = %s",
                    (faculty_name, old_name)
                )
                cursor.execute(
                    "UPDATE faculties SET faculty_name = %s WHERE faculty_id = %s",
                    (faculty_name, faculty_id)
                )
                connection.commit()
                flash("Faculty updated successfully.", "success")

            elif action == "delete":
                faculty_id = request.form.get("faculty_id", type=int)

                cursor.execute(
                    "SELECT faculty_name FROM faculties WHERE faculty_id = %s",
                    (faculty_id,)
                )
                faculty = cursor.fetchone()

                if not faculty:
                    flash("Faculty not found.", "error")
                    return redirect(url_for("manage_faculties"))

                cursor.execute(
                    "SELECT COUNT(*) AS total FROM students WHERE faculty = %s",
                    (faculty["faculty_name"],)
                )
                student_count = cursor.fetchone()["total"]

                cursor.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM lecturer_assignments
                    WHERE faculty = %s
                    """,
                    (faculty["faculty_name"],)
                )
                assignment_count = cursor.fetchone()["total"]

                if student_count or assignment_count:
                    flash(
                        "This faculty is still used by student records or "
                        "lecturer assignments. Rename it or remove those "
                        "records first.",
                        "error"
                    )
                    return redirect(url_for("manage_faculties"))

                cursor.execute(
                    "DELETE FROM faculties WHERE faculty_id = %s",
                    (faculty_id,)
                )
                connection.commit()
                flash("Faculty removed successfully.", "success")

            else:
                flash("Invalid faculty action.", "error")

            return redirect(url_for("manage_faculties"))

        cursor.execute(
            """
            SELECT
                f.faculty_id,
                f.faculty_name,
                COUNT(DISTINCT s.student_id) AS student_count,
                COUNT(DISTINCT la.assignment_id) AS assignment_count
            FROM faculties f
            LEFT JOIN students s ON s.faculty = f.faculty_name
            LEFT JOIN lecturer_assignments la ON la.faculty = f.faculty_name
            GROUP BY f.faculty_id, f.faculty_name
            ORDER BY f.faculty_name
            """
        )
        faculties = cursor.fetchall()

        return render_template(
            "manage_faculties.html",
            faculties=faculties
        )

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        app.logger.exception("Unable to manage faculties.")
        flash("Unable to manage faculties. Please try again.", "error")
        return redirect(url_for("admin_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


@app.route("/admin/lecturer-assignments", methods=["GET", "POST"])
def manage_lecturer_assignments():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        if request.method == "POST":

            faculty = request.form.get("faculty", "").strip()
            programme_level = request.form.get("programme_level", "").strip()
            lecturer_id = request.form.get("lecturer_id", type=int)

            if not faculty or programme_level not in ["Diploma", "Degree"] or not lecturer_id:
                flash("Please select a faculty, programme level and lecturer.", "error")
                return redirect(url_for("manage_lecturer_assignments"))

            cursor.execute(
                "SELECT faculty_id FROM faculties WHERE faculty_name = %s",
                (faculty,)
            )
            faculty_exists = cursor.fetchone()

            cursor.execute(
                "SELECT lecturer_id FROM lecturers WHERE lecturer_id = %s",
                (lecturer_id,)
            )
            lecturer_exists = cursor.fetchone()

            if not faculty_exists or not lecturer_exists:
                flash("Invalid faculty or lecturer selection.", "error")
                return redirect(url_for("manage_lecturer_assignments"))

            # One lecturer is assigned to each Faculty + Programme Level pair.
            cursor.execute(
                """
                SELECT assignment_id
                FROM lecturer_assignments
                WHERE faculty = %s AND programme_level = %s
                """,
                (faculty, programme_level)
            )
            existing_assignment = cursor.fetchone()

            if existing_assignment:
                cursor.execute(
                    """
                    UPDATE lecturer_assignments
                    SET lecturer_id = %s
                    WHERE assignment_id = %s
                    """,
                    (lecturer_id, existing_assignment["assignment_id"])
                )
                flash("Lecturer assignment updated successfully.", "success")
            else:
                cursor.execute(
                    """
                    INSERT INTO lecturer_assignments
                    (faculty, programme_level, lecturer_id)
                    VALUES (%s, %s, %s)
                    """,
                    (faculty, programme_level, lecturer_id)
                )
                flash("Lecturer assigned successfully.", "success")

            connection.commit()
            return redirect(url_for("manage_lecturer_assignments"))

        cursor.execute(
            """
            SELECT faculty_id, faculty_name AS faculty
            FROM faculties
            ORDER BY faculty_name
            """
        )
        faculties = cursor.fetchall()

        cursor.execute(
            """
            SELECT l.lecturer_id, l.lecturer_name, l.faculty, u.email
            FROM lecturers l
            JOIN users u ON l.user_id = u.user_id
            ORDER BY l.lecturer_name
            """
        )
        lecturers = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                la.assignment_id,
                la.faculty,
                la.programme_level,
                la.lecturer_id,
                l.lecturer_name,
                u.email
            FROM lecturer_assignments la
            JOIN lecturers l ON la.lecturer_id = l.lecturer_id
            JOIN users u ON l.user_id = u.user_id
            ORDER BY la.faculty, la.programme_level
            """
        )
        assignments = cursor.fetchall()

        return render_template(
            "manage_lecturer_assignments.html",
            faculties=faculties,
            lecturers=lecturers,
            assignments=assignments
        )

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        flash(f"Unable to manage lecturer assignments: {error}", "error")
        return redirect(url_for("admin_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


@app.route("/admin/lecturer-assignments/<int:assignment_id>/delete", methods=["POST"])
def delete_lecturer_assignment(assignment_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        cursor.execute(
            "DELETE FROM lecturer_assignments WHERE assignment_id = %s",
            (assignment_id,)
        )
        connection.commit()

        if cursor.rowcount:
            flash("Lecturer assignment removed successfully.", "success")
        else:
            flash("Assignment not found.", "error")

    except mysql.connector.Error as error:
        if connection:
            connection.rollback()

        flash(f"Unable to remove assignment: {error}", "error")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("manage_lecturer_assignments"))



# View Profile
@app.route("/profile", methods=["GET", "POST"])
def view_profile():

    role = session.get("role")
    user_id = session.get("user_id")

    if not user_id or role not in ["Admin", "Lecturer", "Student"]:
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        if request.method == "POST":
            email = request.form.get("email", "").strip()
            current_password = request.form.get("current_password", "")

            if (
                not email
                or email.count("@") != 1
                or any(character.isspace() for character in email)
            ):
                flash("Please enter a valid email address.", "error")
                return redirect(url_for("view_profile"))

            if not current_password:
                flash("Enter your current password to change your email.", "error")
                return redirect(url_for("view_profile"))

            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)
            cursor.execute(
                "SELECT password_hash FROM users WHERE user_id = %s",
                (user_id,)
            )
            account = cursor.fetchone()

            if (
                not account
                or not check_password_hash(
                    account["password_hash"],
                    current_password
                )
            ):
                flash("Current password is incorrect.", "error")
                return redirect(url_for("view_profile"))

            cursor.execute(
                "UPDATE users SET email = %s WHERE user_id = %s",
                (email, user_id)
            )
            connection.commit()
            session["email"] = email
            flash("Email address updated successfully.", "success")
            return redirect(url_for("view_profile"))

        # Get Student Profile
        if role == "Student":

            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)

            cursor.execute(
                """
                SELECT student_id, student_number, student_name
                FROM students
                WHERE user_id = %s
                """,
                (user_id,)
            )

            profile = cursor.fetchone()

            if not profile:
                flash("Student profile not found.", "error")
                return redirect(url_for("student_dashboard"))

            dashboard_endpoint = "student_dashboard"

        # Get Lecturer Profile
        elif role == "Lecturer":

            connection = get_db_connection()
            cursor = connection.cursor(dictionary=True)

            cursor.execute(
                """
                SELECT lecturer_id, lecturer_name, faculty
                FROM lecturers
                WHERE user_id = %s
                """,
                (user_id,)
            )

            profile = cursor.fetchone()

            if not profile:
                flash("Lecturer profile not found.", "error")
                return redirect(url_for("lecturer_dashboard"))

            dashboard_endpoint = "lecturer_dashboard"

        # Get Admin Profile
        else:

            profile = {
                "user_id": user_id
            }

            dashboard_endpoint = "admin_dashboard"

        profile["email"] = session.get("email")
        profile["role"] = role

        return render_template(
            "profile.html",
            profile=profile,
            dashboard_endpoint=dashboard_endpoint
        )

    except mysql.connector.Error as error:

        if connection:
            connection.rollback()

        if error.errno == 1062:
            flash("This email address is already in use.", "error")
            return redirect(url_for("view_profile"))

        app.logger.error("Unable to update or load profile: %s", error)
        if request.method == "POST":
            flash("Unable to update your email address.", "error")
            return redirect(url_for("view_profile"))

        flash("Unable to load profile.", "error")
        return redirect(url_for("home"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


# Private Report Channel - Students and Lecturers
@app.route("/reports/new", methods=["GET", "POST"])
def submit_report():

    role = session.get("role")
    if role not in ["Student", "Lecturer"]:
        return redirect(url_for("home"))

    dashboard_endpoint = (
        "student_dashboard" if role == "Student" else "lecturer_dashboard"
    )
    error_message = None

    if request.method == "POST":
        category = request.form.get("category", "").strip()
        subject = request.form.get("subject", "").strip()
        description = request.form.get("description", "").strip()

        if category not in REPORT_CATEGORIES:
            error_message = "Please select a valid report category."
        elif not subject or len(subject) > 200:
            error_message = "Subject must be between 1 and 200 characters."
        elif not description or len(description) > 5000:
            error_message = "Description must be between 1 and 5000 characters."
        else:
            connection = None
            cursor = None

            try:
                connection = get_db_connection()
                cursor = connection.cursor()
                cursor.execute(
                    """
                    INSERT INTO user_reports
                        (reporter_user_id, category, subject, description)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        session.get("user_id"),
                        category,
                        subject,
                        description
                    )
                )
                connection.commit()
                flash(
                    "Your report was submitted to the Admin team.",
                    "success"
                )
                return redirect(url_for("submit_report"))

            except mysql.connector.Error:
                if connection:
                    connection.rollback()

                app.logger.exception("Unable to save a user report.")
                error_message = (
                    "The report could not be submitted. Please try again."
                )

            finally:
                if cursor:
                    cursor.close()

                if connection:
                    connection.close()

    return render_template(
        "submit_report.html",
        categories=REPORT_CATEGORIES,
        dashboard_endpoint=dashboard_endpoint,
        form_data=request.form if request.method == "POST" else {},
        error=error_message
    )


# Admin - Private Report Inbox
@app.route("/admin/reports")
def admin_reports():

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT
                r.report_id,
                r.reporter_user_id,
                r.category,
                r.subject,
                r.description,
                r.status,
                r.created_at,
                r.updated_at,
                COALESCE(u.email, 'Deleted account') AS reporter_email,
                COALESCE(u.role, 'Deleted account') AS reporter_role,
                CASE
                    WHEN u.role = 'Student' THEN s.student_name
                    WHEN u.role = 'Lecturer' THEN l.lecturer_name
                    ELSE COALESCE(u.email, 'Deleted account')
                END AS reporter_name,
                CASE
                    WHEN u.role = 'Student' THEN s.faculty
                    WHEN u.role = 'Lecturer' THEN l.faculty
                    ELSE NULL
                END AS reporter_faculty
            FROM user_reports r
            LEFT JOIN users u ON u.user_id = r.reporter_user_id
            LEFT JOIN students s ON s.user_id = u.user_id
            LEFT JOIN lecturers l ON l.user_id = u.user_id
            ORDER BY
                FIELD(r.status, 'Open', 'In Progress', 'Resolved'),
                r.created_at DESC,
                r.report_id DESC
            """
        )
        reports = cursor.fetchall()

        return render_template(
            "admin_reports.html",
            reports=reports,
            statuses=REPORT_STATUSES
        )

    except mysql.connector.Error:
        app.logger.exception("Unable to load the Admin report inbox.")
        flash("Unable to load reports. Please try again.", "error")
        return redirect(url_for("admin_dashboard"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()


@app.route(
    "/admin/reports/<int:report_id>/status",
    methods=["POST"]
)
def update_report_status(report_id):

    if session.get("role") != "Admin":
        return redirect(url_for("home"))

    status = request.form.get("status", "").strip()
    if status not in REPORT_STATUSES:
        flash("Please select a valid report status.", "error")
        return redirect(url_for("admin_reports"))

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "SELECT report_id FROM user_reports WHERE report_id = %s",
            (report_id,)
        )

        if not cursor.fetchone():
            flash("Report not found.", "error")
            return redirect(url_for("admin_reports"))

        cursor.execute(
            """
            UPDATE user_reports
            SET status = %s
            WHERE report_id = %s
            """,
            (status, report_id)
        )
        connection.commit()
        flash("Report status updated.", "success")

    except mysql.connector.Error:
        if connection:
            connection.rollback()

        app.logger.exception("Unable to update report status.")
        flash("Unable to update report status. Please try again.", "error")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return redirect(url_for("admin_reports"))


# Logout
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run(debug=False)