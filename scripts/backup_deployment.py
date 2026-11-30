"""Take and independently verify a stopped deployment checkpoint, including original files."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.infra.backup import create_upgrade_backup
from backend.maintenance import runtime_guard
from backend.security.store import list_tenants

if __name__ == "__main__":
    with runtime_guard(shared=False):
        print(create_upgrade_backup(list_tenants()).name)
