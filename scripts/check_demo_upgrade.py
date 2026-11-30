"""Exercise the checked-out 1.4.0 installer and the current one against the same disposable MySQL databases."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
OLD_COMMIT = "37205d2a2b3bc799a86440e54c66b9785682732b"


def check(value: bool, message: str) -> None:
    if not value:
        raise RuntimeError(message)


def stage(old: bool, root: Path, work: Path) -> None:
    sys.path.insert(0, str(root))
    from backend import db, demo_pack, main
    from backend.infra import migrations
    from backend.kernel import elements
    from backend.security import demo_space, store
    from backend.version import APP_VERSION

    check(Path(demo_pack.__file__).resolve().is_relative_to(root), "Installer did not run from the selected version")
    check(bool(main.app.routes), "Installed web application was not assembled")
    before_path = work / "before.json"
    if old:
        from tests.fixtures.v070.load import load_fixture

        check(APP_VERSION == "1.4.0", "The original application is required")
        load_fixture()
    receipt = migrations.run_migrations()
    token = store.login("fixture.superadmin", "SyntheticFixture9!", "127.0.0.1", "demo-upgrade")
    origin = store.authenticate_session(token, "demo-upgrade")[0]
    snapshots = {}
    historic = {} if old else json.loads(before_path.read_text())
    for name in ("demo-eqp", "demo-con"):
        version = demo_pack.run(origin, name, "load")
        check(version["version"] == APP_VERSION, "Installed pack version mismatch")
        with demo_space.baseline_actor(origin, name, "modeler"), closing(db.connect()) as conn, conn:
            installation = demo_pack.installation(conn)

            # Capture the entire original signed version rows. Their dates and owners
            # must survive even when a new revision is independently published.
            def history() -> set[str]:
                return {
                    hashlib.sha256(json.dumps(dict(row), sort_keys=True, default=str).encode()).hexdigest()
                    for row in conn.execute("SELECT * FROM versions")
                }

            if old and name == "demo-con":
                from backend.api.v1.core import entity_action_in_transaction

                eid = "DEMO14-CON-rule-refund"
                entity = db.entity_json(conn.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone())
                draft = entity_action_in_transaction(
                    conn, eid, {"action": "revise", "expected_version": entity["version"], "reason": "验收人工修订"}
                )
                elements.update_draft(
                    conn,
                    draft,
                    {
                        "expected_version": draft["version"],
                        "summary": "经办人员保留的保证金口径",
                        "reason": "验收人工记录",
                    },
                )
            if old:
                snapshots[name] = {
                    "history": sorted(history()),
                    "entities": installation["entities"],
                    "fingerprint": installation["fingerprint"],
                }
            else:
                previous = historic[name]
                check(set(previous["history"]) <= history(), "Original asset version changed")
                check(set(previous["entities"]) <= set(installation["entities"]), "Original asset ID lost")
                check(installation["retained_edits"] == (name == "demo-con"), "Original manual changes misclassified")
                if name == "demo-con":
                    row = conn.execute(
                        "SELECT summary,status FROM entities WHERE id='DEMO14-CON-rule-refund'"
                    ).fetchone()
                    check(row[0] == "经办人员保留的保证金口径" and row[1] == "draft", "Manual draft was overwritten")
                else:
                    row = conn.execute(
                        "SELECT m.element_key,e.status FROM entity_meta m JOIN entities e ON e.id=m.entity_id "
                        "WHERE m.entity_id='DEMO14-EQP-object_type-contracts'"
                    ).fetchone()
                    check(
                        bool(row and row[0] == "contract" and row[1] == "published"),
                        "Stable business ID did not receive a published revision",
                    )
                snapshots[name] = {
                    "previous_versions": len(previous["history"]),
                    "current_versions": len(history()),
                    "retained_edits": installation["retained_edits"],
                }
        if not old:
            check(demo_pack.run(origin, name, "load") == version, "Upgrade replay changed the installed state")
    if old:
        before_path.write_text(json.dumps(snapshots))
    else:
        check(bool(receipt["backup"]), "Upgrade did not take a verified deployment backup")
        (work / "result.json").write_text(
            json.dumps(
                {
                    "source_commit": OLD_COMMIT,
                    "source_version": "1.4.0",
                    "target_version": APP_VERSION,
                    "target_commit": subprocess.check_output(
                        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
                    ).strip(),
                    "verified_upgrade_backup": True,
                    "institutions": snapshots,
                    "idempotent": True,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    old = args.previous_checkout.resolve()
    check(
        subprocess.check_output(["git", "-C", str(old), "rev-parse", "HEAD"], text=True).strip() == OLD_COMMIT,
        "Unexpected original code revision",
    )
    check(
        not subprocess.check_output(
            ["git", "-C", str(old), "status", "--porcelain", "--", "backend", "demo", "migrations", "VERSION"]
        ),
        "Original installer has local changes",
    )
    check(not args.output.exists(), "Choose an unused evidence file")
    ns = "onto_demo_" + secrets.token_hex(8)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "ONTOLOGY_MYSQL_URL", "MYSQL_DATABASE"}}
        env.update(
            MYSQL_DATABASE=ns, ONTOLOGY_STORAGE_ROOT=str(work / "tenants"), ONTOLOGY_BACKUP_DIR=str(work / "backups")
        )
        try:
            for phase, root in (("old", old), ("current", ROOT)):
                subprocess.run(
                    [sys.executable, "-I", str(HERE), phase, str(root), str(work)], cwd=root, env=env, check=True
                )
            args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with args.output.open("x") as stream:
                stream.write((work / "result.json").read_text())
        finally:
            import pymysql

            sys.path.insert(0, str(ROOT))
            from backend.db import mysql_config

            conf = mysql_config()
            conf.update(database="information_schema")
            with pymysql.connect(**conf) as conn, conn.cursor() as cur:
                prefix = ns + "_"
                cur.execute(
                    "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE LEFT(SCHEMA_NAME,%s)=%s",
                    (len(prefix), prefix),
                )
                for (name,) in cur.fetchall():
                    check(name.startswith(prefix) and name.replace("_", "").isalnum(), "Unexpected fixture database")
                    cur.execute("DROP DATABASE `" + name + "`")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] in {"old", "current"}:
        stage(sys.argv[1] == "old", Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        main()
