CREATE TABLE IF NOT EXISTS user_reports (
    report_id INT NOT NULL AUTO_INCREMENT,
    reporter_user_id INT NOT NULL,
    category VARCHAR(100) NOT NULL,
    subject VARCHAR(200) NOT NULL,
    description TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'Open',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (report_id),
    KEY idx_user_reports_status_created (status, created_at),
    KEY idx_user_reports_reporter (reporter_user_id)
);
