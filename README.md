# Centralized Internship Information and Progress Tracking System

A web-based internship management system developed to centralize
internship information, document sharing, and student progress tracking
for students, lecturers, and administrators.

## Live Demo

**System URL:** https://internship-system-3og6.onrender.com

> The application is hosted on Render and uses TiDB Cloud as its cloud
> database. The first request may take longer if the free hosting
> instance has been inactive.

## Project Overview

The system provides separate dashboards based on user roles. It helps
students access internship information and submit progress records,
allows lecturers to monitor assigned students, and gives administrators
tools to manage accounts, internship opportunities, and documents.

## User Roles

  -----------------------------------------------------------------------
  Role                                Main Functions
  ----------------------------------- -----------------------------------
  **Administrator**                   Manage user accounts, create
                                      accounts individually or in bulk,
                                      manage lecturer assignments,
                                      publish internship opportunities,
                                      and manage internship documents.

  **Lecturer**                        View assigned students' internship
                                      progress and download submitted
                                      weekly reports and offer letters.

  **Student**                         View internship opportunities and
                                      shared documents, manage internship
                                      information, upload an offer
                                      letter, and submit weekly training
                                      records.
  -----------------------------------------------------------------------

## Main Features

-   **Role-based login and dashboards** for administrators, lecturers,
    and students.
-   **Account management**, including account creation, editing,
    deletion, and bulk student account creation.
-   **Lecturer assignment management** to associate lecturers with
    students.
-   **Internship opportunity management** for publishing and updating
    company and position information.
-   **Document management** for uploading, downloading, and deleting
    internship-related documents.
-   **Student internship information** for maintaining internship
    details and uploading an offer letter.
-   **Weekly progress tracking** through student training record
    submissions.
-   **Lecturer progress monitoring** for reviewing assigned students'
    progress and accessing submitted files.
-   **Password security**, including hashed passwords and a forced
    password-change step for accounts that require it.

## Technologies Used

  Technology               Purpose
  ------------------------ ---------------------------
  Python                   Main programming language
  Flask                    Web application framework
  HTML                     Web page structure
  CSS                      User interface styling
  MySQL / TiDB Cloud       Relational database
  MySQL Connector/Python   Database connection
  Gunicorn                 Production WSGI server
  Render                   Web application hosting

## System Architecture

The project uses a client-server architecture.

``` text
User (Web Browser)
        |
        v
Flask Web Application
   Hosted on Render
        |
        v
TiDB Cloud Database
   (MySQL compatible)
```

The browser sends requests to the Flask application. The application
processes the requests and reads or updates information in the TiDB
Cloud database.

## Repository Structure

``` text
internship_system/
├── app.py
├── requirements.txt
├── isrgrootx1.pem
├── static/
│   └── style.css
└── templates/
    ├── login.html
    └── ... (other HTML templates)
```

## Local Setup

### 1. Clone the repository

``` bash
git clone https://github.com/0252aiting-sudo/internship_system.git
cd internship_system
```

### 2. Create and activate a virtual environment

``` bash
python -m venv venv
```

Windows:

``` bash
venv\Scripts\activate
```

macOS / Linux:

``` bash
source venv/bin/activate
```

### 3. Install dependencies

``` bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root. Add your own database
connection details and a securely generated Flask secret key.

``` env
SECRET_KEY=your_secret_key
DB_HOST=your_database_host
DB_USER=your_database_username
DB_PASSWORD=your_database_password
DB_NAME=your_database_name
DB_SSL_CA=your_CA_certificate_content
```

Do not commit the `.env` file or publish real database credentials.

### 5. Run the application

``` bash
flask --app app run --debug
```

Open `http://127.0.0.1:5000` in your browser.

> A compatible MySQL/TiDB database with the required tables must be
> configured before the application can be used. The database
> credentials and secret key are not included in this repository.

## Deployment

The live application is deployed using:

-   **Web hosting:** Render
-   **Database hosting:** TiDB Cloud
-   **Production server:** Gunicorn

Render build command:

``` bash
pip install -r requirements.txt
```

Render start command:

``` bash
gunicorn app:app
```

The required environment variables are configured in the hosting service
rather than stored in the source code.

## Security Notes

-   Database credentials and the Flask `SECRET_KEY` should be stored as
    environment variables.
-   Do not upload `.env` files, database passwords, private keys, or
    real user credentials to GitHub.
-   The `isrgrootx1.pem` file in this repository is a public CA root
    certificate used for TLS certificate verification. It is not a
    private key.
-   Use separate demonstration accounts when providing access to
    lecturers or reviewers. Do not publish account passwords in this
    repository.

## Author

**Goh Ai Ting**\
Diploma in Computer Science\
New Era University College

## Project

**Centralized Internship Information and Progress Tracking System**
