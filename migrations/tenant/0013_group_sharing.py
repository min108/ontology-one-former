"""Record an explicit decision before sensitive definitions may enter the group catalog."""

from backend import db

TEST = "tests/migrations/test_group_ontology.py:test_group_schema_preserves_source_and_existing_grants"


def up(conn: db.Connection) -> None:
    if "group_share" not in {r[0] for r in conn.execute("SHOW COLUMNS FROM entity_meta").fetchall()}:
        conn.execute("ALTER TABLE entity_meta ADD COLUMN group_share VARCHAR(16) NOT NULL DEFAULT 'pending'")
