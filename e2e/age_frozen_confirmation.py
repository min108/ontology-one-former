"""Advance one pending approval's deadline in a disposable browser fixture."""

import argparse
import os
from contextlib import closing

from run import database_names

from backend import db
from backend.security import store


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("conversation")
    parser.add_argument("action")
    args = parser.parse_args()
    allowed = database_names(os.environ["MYSQL_DATABASE"], ["hq"])
    tenant = store.get_tenant("hq")
    if not tenant or tenant["db_name"] not in allowed:
        raise RuntimeError("A disposable headquarters fixture is required")
    with closing(db._raw_connection(tenant["db_name"])) as raw:
        with raw.cursor() as cursor:
            changed = cursor.execute(
                "UPDATE ag_pending_actions a JOIN ag_runs r ON r.id=a.run_id SET a.expires_at=%s "
                "WHERE a.id=%s AND r.conversation_id=%s AND a.status='pending' AND r.status='waiting_user'",
                ("2001-01-01T00:00:00+00:00", args.action, args.conversation),
            )
            if changed != 1:
                raise RuntimeError("No matching open confirmation")
        raw.commit()


if __name__ == "__main__":
    main()
