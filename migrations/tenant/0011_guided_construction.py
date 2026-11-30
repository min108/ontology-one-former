"""Scenario requirements and institution-local consultation records."""

from backend import db

TEST = "tests/migrations/test_guided_scenarios.py:test_guidance_is_additive"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_requirements (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, scenario_id VARCHAR(64) NOT NULL,
        usage_ids JSON NOT NULL, kind VARCHAR(64) NOT NULL, title VARCHAR(255) NOT NULL, spec JSON NULL,
        core TINYINT NOT NULL DEFAULT 1,
        status VARCHAR(10) NOT NULL,
        entity_id VARCHAR(191) NULL, candidates JSON NULL,
        fill_plan VARCHAR(12) NULL,
        exclude_reason VARCHAR(500) NULL, origin VARCHAR(8) NOT NULL,
        updated_at VARCHAR(40) NOT NULL,
        KEY ix_requirements_scenario (scenario_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_asks (
        id VARCHAR(64) PRIMARY KEY,
        scenario_id VARCHAR(64) NOT NULL, asker_id VARCHAR(64) NOT NULL, assignee_id VARCHAR(64) NOT NULL,
        status VARCHAR(12) NOT NULL,
        due_at VARCHAR(40) NOT NULL, reminded_at VARCHAR(40) NULL, forwarded_from VARCHAR(64) NULL,
        created_at VARCHAR(40) NOT NULL, sent_at VARCHAR(40) NULL, closed_at VARCHAR(40) NULL,
        KEY ix_ask_assignee (assignee_id, status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_ask_items (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, ask_id VARCHAR(64) NOT NULL,
        kind VARCHAR(8) NOT NULL DEFAULT 'question',
        subject JSON NOT NULL, question VARCHAR(500) NOT NULL, why VARCHAR(500) NOT NULL,
        known JSON NULL,
        options JSON NULL, answer_form VARCHAR(8) NOT NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'open',
        statement_id VARCHAR(64) NULL, forwarded_to VARCHAR(64) NULL, answered_at VARCHAR(40) NULL,
        KEY ix_ask_items_parent (ask_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
