CREATE TABLE IF NOT EXISTS student_supporting_documents (
    document_id INT NOT NULL AUTO_INCREMENT,
    student_id INT NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    file_data LONGBLOB NOT NULL,
    uploaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_id),
    KEY idx_supporting_documents_student_id (student_id)
);
