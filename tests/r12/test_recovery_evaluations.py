"""All published interrupted-turn scenarios run against independent signed MySQL sessions."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from backend.agent import evals


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "durable MySQL workers")
class RecoveryAcceptance(unittest.TestCase):
    def test_recovery_trajectories(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "recovery.json"
            passed = evals.run("recovery", "mock", None, path)
            result = json.loads(path.read_text())
        self.assertGreaterEqual(result["total"], 23)
        self.assertGreaterEqual(sum(case["category"].startswith("场景") for case in result["cases"]), 3)
        self.assertTrue(passed, [(row["id"], row.get("reason")) for row in result["cases"] if not row["passed"]])
