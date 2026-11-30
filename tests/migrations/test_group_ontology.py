"""An actual 0.7 institution retains its contents and explicit grants after federation migration."""

import os
import unittest

from backend.infra import backup, migrations, recovery_schema
from tests.migrations import test_integration as foundation


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "requires disposable MySQL")
class GroupUpgrade(unittest.TestCase):
    setUp = foundation.MigrationMySQL.setUp
    tearDown = foundation.MigrationMySQL.tearDown
    fixture = foundation.MigrationMySQL.fixture

    def test_group_schema_preserves_source_and_existing_grants(self) -> None:
        names = self.fixture()
        before = backup.snapshot_database(names["control"])
        original = backup.snapshot_database(names["dept-01"])
        migrations.run_migrations()
        current = backup.snapshot_database(names["control"])
        self.assertEqual(current["hashes"]["sec_grants"], before["hashes"]["sec_grants"])
        self.assertEqual(len(current["tables"]["fed_domains"]), 24)
        self.assertEqual(current["tables"]["fed_onboarding"], [])
        local = backup.snapshot_database(names["dept-01"])
        for table in ("entities", "relations", "versions"):
            self.assertEqual(local["hashes"][table], original["hashes"][table])
        self.assertIn("group_share", local["columns"]["entity_meta"])
        for snapshot, name in ((local, "tenant"), (current, "control")):
            actual = recovery_schema.validate_schema(snapshot, name)
            prior = recovery_schema.trusted_schema(name, 16)
            for section, definitions in prior.items():
                for table, expected in definitions.items():
                    self.assertEqual(actual[section][table], expected)
            self.assertEqual(actual, recovery_schema.trusted_schema(name, 17 if name == "control" else 16))
