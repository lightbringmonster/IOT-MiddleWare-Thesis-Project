-- 只在已核对实例编号的 mqtt_lab 库中执行。已存在的实验和事件不会被重置。
CREATE TABLE IF NOT EXISTS experiments (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    started_at VARCHAR(35) NOT NULL,
    scenario VARCHAR(20) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS lab_event (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    event_key CHAR(32) CHARACTER SET ascii NOT NULL UNIQUE,
    experiment_id BIGINT UNSIGNED NOT NULL,
    kind VARCHAR(16) NOT NULL,
    who VARCHAR(8) NOT NULL DEFAULT '',
    client_id VARCHAR(32) NOT NULL DEFAULT '',
    topic VARCHAR(128) NOT NULL,
    stamp VARCHAR(35) NOT NULL,
    reported_at VARCHAR(35) DEFAULT NULL,
    flag BOOLEAN DEFAULT NULL,
    qos TINYINT UNSIGNED DEFAULT NULL,
    payload VARBINARY(4096) DEFAULT NULL,
    detail VARCHAR(240) NOT NULL DEFAULT '',
    CONSTRAINT fk_lab_experiment FOREIGN KEY (experiment_id) REFERENCES experiments (id),
    INDEX event_order (experiment_id, id),
    INDEX event_monitor (experiment_id, who, kind, id),
    INDEX event_type (experiment_id, kind, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
