"""Each signed role's full directory can cross the official SDK worker boundary."""

import os
import unittest
from contextlib import ExitStack

from backend import skill_harness_worker
from backend.agent.catalog import MAX_DIRECT_TOOLS, planning_catalog
from backend.agent.evals import Site
from backend.assistant import gateway
from backend.security.context import use_context


@unittest.skipUnless(os.getenv("RUN_JOBS_MYSQL_TESTS") == "1", "signed role tool directories on MySQL")
class RoleToolDirectory(unittest.TestCase):
    def test_general_builder_scoped_member_and_analyst_keep_their_whole_directory(self) -> None:
        with ExitStack() as stack:
            site = Site(stack)
            for role, assistant, scene in (
                ("owner", "builder", None),
                ("owner", "builder", site.scene),
                ("analyst", "analyst", None),
            ):
                with self.subTest(assistant=assistant, scene=bool(scene)):
                    person = site.fixture.identity(site.clients[role])
                    with use_context(person):
                        authorized = gateway.catalog(person, assistant, scene)
                    self.assertTrue(authorized)
                    directory = planning_catalog(authorized, assistant, scenario=bool(scene), group=False)
                    accepted = skill_harness_worker._planning_catalog(directory)
                    self.assertEqual({row["name"] for row in accepted}, {tool.id for tool in authorized})
                    direct = {row["name"] for row in accepted if row["core"]}
                    self.assertLessEqual(len(direct), MAX_DIRECT_TOOLS)
                    if assistant == "builder" and not scene:
                        self.assertEqual(len(direct), MAX_DIRECT_TOOLS)
                        self.assertTrue({"skill.submit", "element.start_revision", "binding.submit"} <= direct)
                        self.assertTrue(any(row["name"] == "feedback.list" and not row["core"] for row in accepted))
                        reversed_rows = planning_catalog(
                            list(reversed(authorized)), assistant, scenario=False, group=False
                        )
                        self.assertEqual(direct, {r["name"] for r in reversed_rows if r["core"]})
