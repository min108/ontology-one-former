"""Prepare only accounts and a local frozen release for the R10 browser journey."""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api.v2.orgs import OrgManageInput  # noqa: E402
from backend.security import directory, store  # noqa: E402
from tests.r4b.test_release_actions import ReleaseActionsHTTP  # noqa: E402


def seed() -> None:
    namespace = os.environ["MYSQL_DATABASE"]
    if not re.fullmatch(r"e2e_r1_[0-9a-f]{24}", namespace):
        raise RuntimeError("Requires an isolated browser database")
    helper = ReleaseActionsHTTP()
    try:
        client = helper.login("fixture.superadmin")
        admin = helper.identity(client)
        tenant = directory.manage(
            admin, OrgManageInput(action="create", name="工程档案核验中心", category="subsidiary", parent_id="hq")
        )
        for user, org, role in (
            ("owner", tenant, "admin"),
            ("reviewer", tenant, "reviewer"),
            ("officer", "hq", "admin"),
        ):
            uid = store.create_user(
                admin,
                username="r10." + user,
                tenant_id=org,
                role=role,
                display_name={"owner": "工程档案负责人", "reviewer": "工程档案审核人", "officer": "集团接入经办人"}[
                    user
                ],
                password="SyntheticFixture9!",
                must_change_password=False,
            )
            if user == "officer":
                store.grant_access(admin, uid, tenant, "read_private", "查阅工程档案接入申请")
                helper.invoke(
                    client, "user.group_duty", {"user_id": uid, "enabled": True, "reason": "审核档案共享标准"}
                )
        owner, reviewer = helper.login("r10.owner"), helper.login("r10.reviewer")
        original = helper.evidence(owner, "工程档案移交时按份登记，每次交接均登记清册份数并由经办人签收。")
        draft = helper.invoke(
            owner,
            "element.create_draft",
            {
                "kind": "data",
                "title": "工程移交清册份数",
                "summary": "记录每次移交的清册份数。",
                "meta": {"element_key": "handover_count"},
                "payload": {
                    "definition": "每次办理工程档案移交的清册份数。",
                    "unit": "份",
                    "grain": "每次交接",
                    "source_refs": [original],
                },
            },
        )["entity"]
        helper.publish_asset(owner, reviewer, draft)
        rel = helper.business(owner, "release.create_draft", {"module_id": "MOD-DEFAULT"})
        helper.business(owner, "release.submit", {"release_id": rel["id"]})
        helper.business(reviewer, "release.publish", {"release_id": rel["id"]})
    finally:
        helper.doCleanups()


if __name__ == "__main__":
    seed()
