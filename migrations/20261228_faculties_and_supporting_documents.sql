CREATE TABLE IF NOT EXISTS faculties (
    faculty_id INT NOT NULL AUTO_INCREMENT,
    faculty_name VARCHAR(255) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (faculty_id),
    UNIQUE KEY uq_faculties_name (faculty_name)
);

INSERT IGNORE INTO faculties (faculty_name)
SELECT DISTINCT TRIM(faculty)
FROM students
WHERE faculty IS NOT NULL AND TRIM(faculty) <> '';

INSERT IGNORE INTO faculties (faculty_name)
SELECT DISTINCT TRIM(faculty)
FROM lecturer_assignments
WHERE faculty IS NOT NULL AND TRIM(faculty) <> '';

CREATE TABLE IF NOT EXISTS student_supporting_documents (
    document_id INT NOT NULL AUTO_INCREMENT,
    student_id INT NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    file_data LONGBLOB NOT NULL,
    uploaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_id),
    KEY idx_supporting_documents_student_id (student_id)
);
