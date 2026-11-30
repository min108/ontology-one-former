"""Retain discarded previews while returning their public version numbers."""

from backend import db

TEST = "tests/r4/test_release_transactions.py:test_discard_preserves_the_preview_and_frees_only_its_reservation"


def up(conn: db.Connection) -> None:
    conn.execute(
        "ALTER TABLE ont_releases DROP INDEX uq_release, "
        "ADD UNIQUE INDEX uq_release (module_id, (IF(status='discarded',NULL,version)))"
    )
    if not getattr(conn, "schema_only", False):
        # Earlier multi-row ngram updates may have committed documents with invisible terms.
        from backend.infra.search_index import rebuild_index

        rebuild_index(conn)
