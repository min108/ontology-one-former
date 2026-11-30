"""Bind a synthetic demo session to its live initiating session and institution."""

from backend import db

TEST = "tests/migrations/test_instance_layer.py:test_upgrade_preserves_ontology_and_adds_empty_instance_metadata"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS demo_persona (
        session_id VARCHAR(64) PRIMARY KEY,origin_session_id VARCHAR(64) NOT NULL,
        origin_user_id VARCHAR(64) NOT NULL,tenant_id VARCHAR(64) NOT NULL,
        persona VARCHAR(32) NOT NULL,created_at VARCHAR(40) NOT NULL,
        KEY ix_demo_origin(origin_session_id,session_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
