"""Upgrade an institution with the original identity and project history intact."""

import os
import unittest

from backend.infra import backup, migrations, recovery_schema
from tests.migrations import test_integration as foundation


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "disposable MySQL")
class AnalysisUpgrade(unittest.TestCase):
    setUp = foundation.MigrationMySQL.setUp
    tearDown = foundation.MigrationMySQL.tearDown
    fixture = foundation.MigrationMySQL.fixture

    def test_analysis_is_additive(self) -> None:
        names = self.fixture()
        before = backup.snapshot_database(names["dept-01"])
        migrations.run_migrations()
        after = backup.snapshot_database(names["dept-01"])
        self.assertEqual(recovery_schema.validate_schema(after, "tenant"), recovery_schema.trusted_schema("tenant", 16))
        for name in ("entities", "versions", "relations"):
            self.assertEqual(before["hashes"][name], after["hashes"][name])
        for table in ("ag_analysis_handles", "feedback_items", "feedback_reporters", "feedback_topics", "work_events"):
            self.assertEqual(after["tables"][table], [])
