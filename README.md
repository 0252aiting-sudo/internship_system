
# Centralized Internship Information and Progress Tracking System

A web-based internship management system developed to centralize internship information, document sharing, and student progress tracking for students, lecturers, and administrators.

## Live Demo

**System URL:** https://internship-system-3og6.onrender.com

The application is hosted on Render and uses TiDB Cloud as its database.

> Note: The first request may take longer if the free hosting instance has been inactive.

## Project Overview

This system provides a centralized platform for managing internship-related information and monitoring student progress.

It provides different functions based on user roles:

- **Administrator:** Manages user accounts, lecturer assignments, internship opportunities, documents, and private reports.
- **Lecturer:** Monitors assigned students, reviews their weekly training records, and can submit private reports to Admin.
- **Student:** Views internship information, accesses shared documents, submits internship progress records, and can report concerns privately.

## Main Features

### 1. User Authentication and Account Management
- Login based on user roles.
- Separate dashboards for administrators, lecturers, and students.
- Users can update their sign-in email from their profile after confirming their current password.
- Create, edit, and delete user accounts.
- Bulk student account creation.
- Password hashing.
- Forced password change for accounts using temporary passwords.
- Show single-account temporary passwords to Admin and download bulk credentials as CSV; account passwords are not emailed.

### 2. Lecturer Assignment Management
- Assign lecturers using faculty values from student accounts and programme level.
- Optionally record a lecturer's faculty without restricting their assignments.
- Allow lecturers to view their assigned students.

### 3. Internship Opportunity Management
- Add, edit, and delete internship opportunities.
- Manage company and position information.
- Allow students to view available internship opportunities.

### 4. Document Management
- Upload, download, and delete internship-related documents.
- Support general and opportunity-specific documents.
- Allow students to access shared internship documents.

### 5. Student Internship Information
- Maintain internship information.
- Upload and manage offer letters.
- Upload additional supporting documents and share them with assigned lecturers.
- Allow lecturers to access student internship documents.

### 6. Weekly Training Records
- Allow students to submit weekly training records.
- Upload weekly report documents.
- Allow lecturers to monitor student progress.
- Download submitted weekly reports.

### 7. Private Report Channel
- Allow students and lecturers to report concerns directly to administrators.
- Let each submitter view their own reports and current statuses; other users cannot see them.
- Allow administrators to review, update, and delete reports as Open, In Progress, or Resolved.

## Technologies Used

| Technology | Purpose |
|---|---|
| Python | Main programming language |
| Flask | Web application framework |
| HTML | Web page structure |
| CSS | User interface styling |
| MySQL | Relational database |
| TiDB Cloud | Cloud database hosting |
| MySQL Connector/Python | Database connection |
| Gunicorn | Production WSGI server |
| Render | Web application hosting |
| GitHub | Source code management |

## System Architecture

The project uses a client-server architecture.

```text
User (Web Browser)
        |
        v
Flask Web Application
   Hosted on Render
        |
        v
TiDB Cloud Database
   (MySQL Compatible)
```

The browser sends requests to the Flask application hosted on Render. The application processes the requests and reads or updates information in the TiDB Cloud database.

Uploaded documents are stored in the database to support persistent file storage.

## Database

The system uses a MySQL-compatible TiDB Cloud database.

Main database tables include:

- `users`
- `students`
- `lecturers`
- `lecturer_assignments`
- `internship_opportunities`
- `internship_documents`
- `internship_records`
- `student_supporting_documents`
- `weekly_training_records`
- `user_reports`

### Database migrations

Before deploying these changes, run the following scripts against the
MySQL/TiDB database configured for the application:

1. [`migrations/20261228_supporting_documents.sql`](./migrations/20261228_supporting_documents.sql)
   creates the student supporting documents table. It is safe to re-run.
2. [`migrations/20261228_optional_lecturer_faculty.sql`](./migrations/20261228_optional_lecturer_faculty.sql)
   adds an optional faculty field to lecturer records. Run this script once.
3. [`migrations/20261228_user_reports.sql`](./migrations/20261228_user_reports.sql)
   creates the private report inbox for students, lecturers, and Admin.
4. [`migrations/20261229_user_reports_nullable_reporter.sql`](./migrations/20261229_user_reports_nullable_reporter.sql)
   allows account deletion while retaining submitted reports with a deleted-account identity.

Run all four scripts against the same TiDB database used by the deployed
application. Faculty choices for lecturer assignments come from the faculty
values currently recorded on student accounts; there is no separate faculty
management table or page.

## Repository Structure

```text
internship_system/
│
├── app.py
├── requirements.txt
├── isrgrootx1.pem
│
├── static/
│   └── style.css
│
└── templates/
    ├── admin_dashboard.html
    ├── bulk_create_students.html
    ├── change_password.html
    ├── create_account.html
    ├── documents.html
    ├── edit_account.html
    ├── edit_opportunity.html
    ├── lecturer_dashboard.html
    ├── lecturer_progress.html
    ├── login.html
    ├── manage_accounts.html
    ├── manage_lecturer_assignments.html
    ├── opportunities.html
    ├── profile.html
    ├── student_dashboard.html
    ├── student_documents.html
    ├── student_internship_information.html
    ├── student_opportunities.html
    └── weekly_training_records.html
```

## Local Setup

### 1. Clone the Repository

```bash
git clone https://github.com/0252aiting-sudo/internship_system.git
cd internship_system
```

### 2. Create a Virtual Environment

```bash
python -m venv venv
```

Activate the environment:

**Windows**
```bash
venv\Scripts\activate
```

**macOS / Linux**
```bash
source venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create a `.env` file in the project root directory.

Add the following environment variables with your own database credentials:

```env
SECRET_KEY=your_secret_key
DB_HOST=your_database_host
DB_USER=your_database_username
DB_PASSWORD=your_database_password
DB_NAME=your_database_name
DB_SSL_CA=your_CA_certificate_content
```

A compatible MySQL or TiDB database with the required tables must be configured before running the application.
The application does not send account passwords by email. A single-account
temporary password is shown to Admin after creation; bulk creation downloads
a CSV containing the generated passwords. Share these credentials securely
and delete the CSV after distribution.

### 5. Run the Application

```bash
flask --app app run --debug
```

Open the following address in your browser:

```text
http://127.0.0.1:5000
```

## Deployment

The application is deployed using Render and TiDB Cloud.

**Render Configuration**

Build Command:

```bash
pip install -r requirements.txt
```

Start Command:

```bash
gunicorn app:app
```

Database credentials and the Flask secret key are configured through
environment variables in Render.

## Security Notes

- Database credentials and the Flask `SECRET_KEY` are stored as environment variables.
- Passwords are stored using password hashing.
- New and reset passwords are temporary and must be changed at the next login.
- Bulk account CSV files contain plaintext temporary passwords; restrict access
  and delete them after securely distributing the credentials.
- The `.env` file is excluded from Git tracking.
- The `isrgrootx1.pem` file is a public CA root certificate used for TLS certificate verification. It is not a private key.
- Do not publish real user passwords or private credentials.

## Author

**Goh Ai Ting**

Diploma in Computer Science  
New Era University College

## Project Title

**Centralized Internship Information and Progress Tracking System**
