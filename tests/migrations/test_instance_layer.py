"""Upgrade actual legacy data and verify metadata tables and the known restore definition."""

import os
import unittest

from backend.infra import backup, migrations, recovery_schema
from tests.migrations import test_integration as foundation


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "MySQL upgrade fixture")
class InstanceLayerUpgrade(unittest.TestCase):
    setUp = foundation.MigrationMySQL.setUp
    tearDown = foundation.MigrationMySQL.tearDown
    fixture = foundation.MigrationMySQL.fixture

    def test_upgrade_preserves_ontology_and_adds_empty_instance_metadata(self) -> None:
        names = self.fixture()
        original = backup.snapshot_database(names["dept-01"])
        migrations.run_migrations()
        ctrl = backup.snapshot_database(names["control"])
        self.assertEqual(
            recovery_schema.validate_schema(ctrl, "control"), recovery_schema.trusted_schema("control", 11)
        )
        self.assertEqual(ctrl["tables"]["demo_persona"], [])
        current = backup.snapshot_database(names["dept-01"])
        self.assertEqual(
            recovery_schema.validate_schema(current, "tenant"), recovery_schema.trusted_schema("tenant", 15)
        )
        for table in ("entities", "relations", "versions"):
            self.assertEqual(current["hashes"][table], original["hashes"][table])
        for table in ("ont_bindings", "cq_runs", "competency_questions", "org_settings"):
            self.assertEqual(current["tables"][table], [])
        self.assertEqual(migrations.run_migrations(), {"backup": None, "migrated": []})
