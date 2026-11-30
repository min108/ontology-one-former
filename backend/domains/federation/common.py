"""Transactions and source-bound scope for the group metadata store."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from uuid import uuid4

from backend import db
from backend.core.errors import ApiError
from backend.infra.migrations import database_name
from backend.security import store
from backend.security.context import Principal


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def unpack(value: object, default: object = None) -> object:
    return json.loads(value) if isinstance(value, str) else value if value is not None else default


def digest(value: object) -> str:
    return sha256(encode(value).encode()).hexdigest()


def token(prefix: str) -> str:
    return prefix + "-" + uuid4().hex[:24]


def module_id(tenant: str, module: str) -> str:
    return "FM-" + digest([tenant, module])[:32]


def home(person: Principal) -> None:
    if person.identity_kind != "session" or person.readonly or person.tenant_id != person.home_tenant_id:
        raise ApiError("PERMISSION_DENIED")


def manager(person: Principal, local: dict) -> None:
    home(person)
    if person.role != "admin" and (person.role != "modeler" or local.get("owner_user_id") != person.user_id):
        raise ApiError("PERMISSION_DENIED", "请由该组成部分的负责人或本机构管理员办理。")


def headquarters(person: Principal) -> bool:
    return person.home_tenant_id == "hq" or (
        person.home_tenant_id == "demo-hq" and person.session_id.startswith("DMS-")
    )


def core_key(person: Principal) -> str:
    return "demo_core" if person.home_tenant_id.startswith("demo-") else "group_core"


def steward(person: Principal) -> None:
    home(person)
    if not headquarters(person) or "group_steward" not in person.duties:
        raise ApiError("PERMISSION_DENIED")


def audience(person: Principal) -> dict[str, dict]:
    from backend.federation import _audience_scope

    return {t["id"]: t for t in _audience_scope(person, store.authorized_read_tenants(person))}


@contextmanager
def control(person: Principal, *, write: bool = False) -> Iterator[db.Connection]:
    if write:
        home(person)
    factory = store.authorized_control_connection(person) if write else store.control_connection()
    with factory as raw:
        if not write:
            store.assert_principal_current(person)
        yield db.Connection(raw, readonly=not write)


def own_schema(person: Principal) -> str:
    home(person)
    return "`" + database_name(person.database_name) + "`."


def audit(conn: db.Connection, person: Principal, action: str, resource: str, **detail: object) -> None:
    with conn.raw.cursor() as cursor:
        store._audit(cursor, person, action, resource, "success", detail)


def local_module(conn: db.Connection, person: Principal, module: str, *, lock: bool = False) -> dict:
    row = conn.execute(
        "SELECT * FROM " + own_schema(person) + "ont_modules WHERE id=?" + (" FOR UPDATE" if lock else ""), (module,)
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    return dict(row)


def wall(conn: db.Connection, origin: str, target: str) -> int:
    if origin == target:
        return 3
    a, b = sorted((origin, target))
    row = conn.execute(
        "SELECT MIN(max_level) FROM fed_barriers WHERE a_tenant=? AND b_tenant=? AND (valid_to IS NULL OR valid_to>=?)",
        (a, b, db.now()[:10]),
    ).fetchone()
    return row[0] if row[0] is not None else 3


@contextmanager
def own_business(conn: db.Connection, person: Principal) -> Iterator[db.Connection]:
    """Keep local proposal creation and the group decision in the same MySQL transaction."""
    home(person)
    prior = database_name(conn.execute("SELECT DATABASE()").fetchone()[0])
    with conn.raw.cursor() as cursor:
        cursor.execute("USE " + own_schema(person).rstrip("."))
    local = db.Connection(conn.raw, person, project_search=True)
    try:
        yield local
        local.flush_search_changes()
    finally:
        with conn.raw.cursor() as cursor:
            cursor.execute(f"USE `{prior}`")
