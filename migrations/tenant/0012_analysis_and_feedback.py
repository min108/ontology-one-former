"""Published analysis, private replay instructions and the analysis-to-construction feedback loop."""

from backend import db

TEST = "tests/migrations/test_analysis_workspace.py:test_analysis_is_additive"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS ag_analysis_handles (
        id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL, owner_user_id VARCHAR(64) NOT NULL,
        recipe_enc MEDIUMBLOB NOT NULL, result_hash CHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL,
        KEY ix_analysis_conversation (conversation_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS feedback_items (
        id VARCHAR(64) PRIMARY KEY, type VARCHAR(24) NOT NULL, title VARCHAR(255) NOT NULL, detail TEXT NULL,
        source VARCHAR(16) NOT NULL, element_refs JSON NULL, run_id VARCHAR(64) NULL, artifact_id VARCHAR(64) NULL,
        event_id VARCHAR(64) NULL, module_id VARCHAR(64) NULL, status VARCHAR(16) NOT NULL DEFAULT 'open',
        changeset_id VARCHAR(64) NULL, dismiss_reason VARCHAR(500) NULL, created_by VARCHAR(64) NOT NULL,
        created_at VARCHAR(40) NOT NULL, handled_by VARCHAR(64) NULL, handled_at VARCHAR(40) NULL,
        times_reported INT NOT NULL DEFAULT 1, last_reported_at VARCHAR(40) NOT NULL, version INT NOT NULL DEFAULT 1,
        KEY ix_feedback_status (status,last_reported_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS feedback_topics (
        digest CHAR(64) PRIMARY KEY, item_id VARCHAR(64) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS feedback_reporters (
        item_id VARCHAR(64) NOT NULL, user_id VARCHAR(64) NOT NULL, reported_at VARCHAR(40) NOT NULL,
        PRIMARY KEY (item_id,user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS work_events (
        id VARCHAR(64) PRIMARY KEY, event_type VARCHAR(32) NOT NULL, title VARCHAR(255) NOT NULL,
        occurred_at VARCHAR(40) NOT NULL, actor_user_id VARCHAR(64) NOT NULL, participants JSON NULL,
        sources JSON NULL, assets JSON NULL, result JSON NULL, run_id VARCHAR(64) NULL,
        visibility VARCHAR(16) NOT NULL DEFAULT 'private', KEY ix_ev_time (occurred_at), KEY ix_ev_type (event_type)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
