"""Allowlisted metadata only: never serialize message arguments or exception text."""

import json
import logging
from datetime import UTC, datetime


class MetadataFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = {key: getattr(record, key, "") for key in ("request_id", "actor_id", "tenant_id", "capability_id")}
        for key in ("method", "status"):
            if hasattr(record, key):
                fields[key] = getattr(record, key)
        fields.update(
            timestamp=datetime.fromtimestamp(record.created, UTC).isoformat(), level=record.levelname, event=record.name
        )
        return json.dumps(fields, ensure_ascii=False)


def install_metadata_logging() -> None:
    """Emit only installation-controlled field names from both ASGI applications."""
    for name in ("backend", "ontology.http", "uvicorn.access"):
        logger = logging.getLogger(name)
        handler = logging.StreamHandler()
        handler.setFormatter(MetadataFormatter())
        logger.handlers = [handler]
        logger.propagate = False
        logger.setLevel(logging.INFO)
    # Outbound identity exchanges may include a provider-specific query in a URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def request_completed(scope: dict, method: str, status: int) -> None:
    state = scope.get("state", {})
    principal = state.get("principal")
    extra = {
        "request_id": state.get("request_id", ""),
        "actor_id": getattr(principal, "user_id", ""),
        "tenant_id": getattr(principal, "tenant_id", ""),
        "method": method,
        "status": status,
    }
    if principal and scope.get("path", "").startswith("/api/v2/capabilities/"):
        from backend.capabilities.registry import registry

        ident = scope["path"].split("/")[-1].removesuffix(":invoke")
        if ident in registry.entries:
            extra["capability_id"] = ident
    logging.getLogger("ontology.http").info("http", extra=extra)
