"""Institution-local encrypted assistant conversations, leased runs, replayable events and receipts."""

from backend import db

TEST = "tests/migrations/test_agent_platform.py:test_encrypted_platform_upgrade"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_conversations (
        id VARCHAR(64) PRIMARY KEY,
        assistant VARCHAR(16) NOT NULL,
        mode VARCHAR(16) NOT NULL DEFAULT 'general',
        scenario_id VARCHAR(64) NULL,
        title VARCHAR(255) NOT NULL, owner_user_id VARCHAR(64) NOT NULL,
        status VARCHAR(16) NOT NULL DEFAULT 'active',
        context JSON NULL,
        summary_enc MEDIUMBLOB NULL,
        preauth JSON NULL,
        created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, last_message_at VARCHAR(40) NULL,
        retention_until VARCHAR(40) NULL,
        KEY ix_conv_owner (owner_user_id, assistant, updated_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_messages (
        id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL, seq INT NOT NULL,
        role VARCHAR(16) NOT NULL,
        content_enc MEDIUMBLOB NOT NULL,
        run_id VARCHAR(64) NULL, attachments JSON NULL, created_at VARCHAR(40) NOT NULL,
        UNIQUE KEY uq_msg (conversation_id, seq)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_runs (
        id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL,
        kind VARCHAR(16) NOT NULL,
        status VARCHAR(16) NOT NULL,
        waiting_on VARCHAR(16) NOT NULL DEFAULT 'none',
        stage VARCHAR(32) NULL, stage_message VARCHAR(255) NULL,
        plan JSON NULL,
        principal JSON NOT NULL,
        model_profile VARCHAR(8) NOT NULL, limits JSON NOT NULL,
        segment INT NOT NULL DEFAULT 1,
        `usage` JSON NULL, error JSON NULL,
        parent_run_id VARCHAR(64) NULL, cancel_requested TINYINT NOT NULL DEFAULT 0,
        created_at VARCHAR(40) NOT NULL, started_at VARCHAR(40) NULL, finished_at VARCHAR(40) NULL,
        KEY ix_run_conv (conversation_id, created_at), KEY ix_run_status (status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_steps (
        id VARCHAR(64) PRIMARY KEY, run_id VARCHAR(64) NOT NULL, seq INT NOT NULL,
        type VARCHAR(16) NOT NULL,
        capability_id VARCHAR(100) NULL, title VARCHAR(255) NOT NULL,
        status VARCHAR(16) NOT NULL,
        args_digest CHAR(64) NULL, result_digest CHAR(64) NULL, result_enc MEDIUMBLOB NULL,
        error_code VARCHAR(64) NULL, duration_ms INT NULL, idempotency_key CHAR(64) NULL,
        started_at VARCHAR(40) NOT NULL, finished_at VARCHAR(40) NULL,
        UNIQUE KEY uq_step (run_id, seq), KEY ix_step_idem (idempotency_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_events (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, run_id VARCHAR(64) NOT NULL, seq INT NOT NULL,
        type VARCHAR(32) NOT NULL, payload JSON NOT NULL, created_at VARCHAR(40) NOT NULL,
        UNIQUE KEY uq_evt (run_id, seq)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_pending_actions (
        id VARCHAR(64) PRIMARY KEY, run_id VARCHAR(64) NOT NULL, step_id VARCHAR(64) NOT NULL,
        type VARCHAR(16) NOT NULL,
        capability_id VARCHAR(100) NULL, level VARCHAR(4) NULL,
        args_enc MEDIUMBLOB NULL, args_digest CHAR(64) NULL,
        display JSON NOT NULL,
        status VARCHAR(16) NOT NULL DEFAULT 'pending',
        answer_enc MEDIUMBLOB NULL, answered_by VARCHAR(64) NULL, answered_at VARCHAR(40) NULL,
        expires_at VARCHAR(40) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_attachments (
        id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL,
        filename VARCHAR(255) NOT NULL, media_type VARCHAR(100) NOT NULL,
         size_bytes BIGINT NOT NULL, sha256 CHAR(64) NOT NULL,
        storage_path VARCHAR(500) NOT NULL, text_path VARCHAR(500) NULL, status VARCHAR(16) NOT NULL,
        table_path VARCHAR(500) NULL,
        material_id VARCHAR(191) NULL,
        created_by VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL, expires_at VARCHAR(40) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_receipts (
        id VARCHAR(64) PRIMARY KEY, run_id VARCHAR(64) NULL,
        kind VARCHAR(16) NOT NULL,
        spec_enc MEDIUMBLOB NOT NULL,
        sources JSON NOT NULL,
        row_count INT NULL, scanned_rows INT NULL, truncated TINYINT NOT NULL DEFAULT 0,
        result_hash CHAR(64) NULL, as_of VARCHAR(40) NULL, created_at VARCHAR(40) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_usage_daily (
        day CHAR(10) NOT NULL, user_id VARCHAR(64) NOT NULL,
         assistant VARCHAR(16) NOT NULL, model VARCHAR(100) NOT NULL,
        runs INT NOT NULL DEFAULT 0, input_tokens BIGINT NOT NULL DEFAULT 0, output_tokens BIGINT NOT NULL DEFAULT 0,
        PRIMARY KEY (day, user_id, assistant, model)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
