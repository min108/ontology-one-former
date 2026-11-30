"""Enterprise identity upgrades retain existing password users, grants and audit records."""

import os
import unittest

from backend.infra import backup, migrations
from backend.infra.recovery_schema import validate_schema
from tests.migrations import test_integration as foundation


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "requires disposable MySQL")
class WorkforceMigration(unittest.TestCase):
    setUp = foundation.MigrationMySQL.setUp
    tearDown = foundation.MigrationMySQL.tearDown
    fixture = foundation.MigrationMySQL.fixture

    def test_workforce_upgrade_is_additive(self) -> None:
        names = self.fixture()
        before = backup.snapshot_database(names["control"])
        migrations.run_migrations()
        after = backup.snapshot_database(names["control"])
        for table in ("sec_grants", "sec_audit"):
            self.assertEqual(before["hashes"][table], after["hashes"][table])
        self.assertEqual(
            [u["id"] for u in before["tables"]["sec_users"]], [u["id"] for u in after["tables"]["sec_users"]]
        )
        self.assertEqual(after["tables"]["sec_user_identities"], [])
        self.assertEqual(after["tables"]["sec_oidc_challenges"], [])
        validate_schema(after, "control")
