"""Upgrade an actual v9 tenant with a live reservation and rebuild its source index."""

import os
import shutil
import unittest
from contextlib import closing
from unittest.mock import patch

from backend import db
from backend.infra import migrations
from tests.migrations import test_r4b1 as institution


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "MySQL migration fixture")
class ReleaseReservationUpgrade(unittest.TestCase):
    setUp = institution.InstitutionMigration.setUp
    tearDown = institution.InstitutionMigration.tearDown
    fixture = institution.InstitutionMigration.fixture
    v8_migrations = institution.InstitutionMigration.v8_migrations

    def test_v9_upgrade_preserves_releases_and_frees_discarded_numbers(self) -> None:
        names = self.fixture()
        prior = self.v8_migrations()
        (search,) = (migrations.ROOT / "tenant").glob("0006_*.py")
        shutil.copy2(search, prior / "tenant" / search.name)
        with patch.object(migrations, "ROOT", prior):
            migrations.run_migrations()
        database = names["dept-01"]
        statement = (
            "INSERT INTO ont_releases(id,module_id,version,status,bump,changelog,manifest_hash,created_by,created_at) "
            "VALUES(?,'MOD-DEFAULT','1.0.0',?,'major','首版',?,'fixture',?)"
        )
        with closing(db._raw_connection(database)) as raw:
            conn = db.Connection(raw)
            conn.execute(statement, ("release-original", "draft", "a" * 64, db.now()))
            conn.execute("DELETE FROM search_index WHERE doc_id='el:FIXTURE-KNOWLEDGE-001'")
            conn.commit()
        migrations.run_migrations()
        with closing(db._raw_connection(database)) as raw:
            conn = db.Connection(raw)
            original = conn.execute("SELECT * FROM ont_releases WHERE id='release-original'").fetchone()
            self.assertEqual((original["version"], original["manifest_hash"]), ("1.0.0", "a" * 64))
            self.assertIsNotNone(
                conn.execute("SELECT doc_id FROM search_index WHERE doc_id='el:FIXTURE-KNOWLEDGE-001'").fetchone()
            )
            with self.assertRaises(db.pymysql.IntegrityError):
                conn.execute(statement, ("release-new", "draft", "b" * 64, db.now()))
            conn.execute("UPDATE ont_releases SET status='discarded' WHERE id='release-original'")
            conn.execute(statement, ("release-new", "draft", "b" * 64, db.now()))
            conn.commit()
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ont_releases WHERE version='1.0.0'").fetchone()[0], 2)
        self.assertEqual(migrations.run_migrations(), {"backup": None, "migrated": []})
