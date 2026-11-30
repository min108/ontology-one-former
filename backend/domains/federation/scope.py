"""A requested query scope can only narrow the principal's current institutional grants."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from backend.security.context import Principal

_requested = ContextVar[str | None]("institution_query_scope", default=None)


@contextmanager
def request_scope(value: str | None) -> Iterator[None]:
    token = _requested.set(value)
    try:
        yield
    finally:
        _requested.reset(token)


def effective(person: Principal, grants: dict[str, dict]) -> dict[str, dict]:
    value = _requested.get()
    if value is None or value == "group":
        return grants
    ids = {person.tenant_id}
    if value.startswith("org:") and len(value) <= 1024:
        parts = value[4:].split(",")
        ids = set(parts) if all(re.fullmatch(r"[\w-]{1,64}", v, re.ASCII) for v in parts) else set()
    elif value != "self":
        ids = set()
    return {k: v for k, v in grants.items() if k in ids}


def requested() -> str | None:
    return _requested.get()
