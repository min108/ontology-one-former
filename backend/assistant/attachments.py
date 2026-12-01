"""Private originals are encrypted in the owner's institution before a person can promote them."""

from base64 import b64decode, b64encode
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile

from backend import db, storage
from backend.assistant import crypto, store
from backend.capabilities.construction import Upload, incoming_upload, upload
from backend.capabilities.context import CapabilityContext
from backend.core.errors import ApiError
from backend.security.context import Principal

MAX_BYTES = 8 * 1024 * 1024
TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}


def location(ident: str, *, create: bool = False) -> Path:
    return storage.scoped_path(
        "data/runtime/assistant/" + ident + ".ag", allowed=("data/runtime/assistant",), create_parent=create
    )


def add(person: Principal, cid: str, file: UploadFile) -> dict:
    name = Path((file.filename or "").replace("\\", "/")).name[:240]
    suffix = Path(name).suffix.lower()
    if suffix not in TYPES or not name:
        raise ApiError("UPLOAD_REJECTED")
    ident = store.identifier("F")
    with closing(db.connect()) as conn, conn:
        conv = store.owned(conn, person, cid, lock=True)
        if conv["status"] != "active":
            raise ApiError("PRECONDITION_FAILED")
        count = conn.execute("SELECT count(*) FROM ag_attachments WHERE conversation_id=?", (cid,)).fetchone()[0]
        if count >= 16:
            raise ApiError("QUOTA_EXCEEDED")
        raw = file.file.read(MAX_BYTES + 1)
        if not raw or len(raw) > MAX_BYTES:
            raise ApiError("UPLOAD_REJECTED")
        stamp = db.now()
        packet = crypto.seal(person.tenant_id, ident, "attachment", {"file": b64encode(raw).decode("ascii")})
        path = location(ident, create=True)
        try:
            storage.write_bytes(path, packet, overwrite=False)
            conn.execute(
                "INSERT INTO ag_attachments(id,conversation_id,filename,media_type,"
                "size_bytes,sha256,storage_path,status,created_by,created_at,expires_at) "
                "VALUES(?,?,?,?,?,?,?,'private',?,?,?)",
                (
                    ident,
                    cid,
                    name,
                    TYPES[suffix],
                    len(raw),
                    sha256(raw).hexdigest(),
                    "data/runtime/assistant/" + ident + ".ag",
                    person.user_id,
                    stamp,
                    None,
                ),
            )
            conn.execute("UPDATE ag_conversations SET updated_at=? WHERE id=?", (stamp, cid))
            conn.commit()
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return {"id": ident, "filename": name, "size_bytes": len(raw), "status": "private"}


def read(conn: db.Connection, person: Principal, cid: str, ident: str) -> tuple[dict, bytes]:
    store.owned(conn, person, cid)
    row = conn.execute(
        "SELECT * FROM ag_attachments WHERE conversation_id=? AND id=? AND created_by=?", (cid, ident, person.user_id)
    ).fetchone()
    if not row:
        raise ApiError("NOT_FOUND")
    if row["expires_at"] and row["expires_at"] < db.now():
        raise ApiError("ACTION_EXPIRED")
    path = location(row["id"])
    if not path.is_file():
        raise ApiError("NOT_FOUND", "原附件已不在本机，请重新上传。")
    packet = crypto.unseal(person.tenant_id, row["id"], "attachment", storage.read_bytes(path))
    data = b64decode(packet["file"], validate=True)
    if len(data) != row["size_bytes"] or sha256(data).hexdigest() != row["sha256"]:
        raise ApiError("DATA_CHANGED")
    return row, data


def promote(ctx: CapabilityContext, cid: str, ident: str) -> dict:
    conn = ctx.require_transaction()
    record, data = read(conn, ctx.principal, cid, ident)
    if record["material_id"]:
        return {"id": record["material_id"], "filename": record["filename"]}
    kind = "dataset" if Path(record["filename"]).suffix.lower() in {".xlsx", ".csv"} else "material"
    file = UploadFile(file=BytesIO(data), filename=record["filename"])
    slot = incoming_upload.set(file)
    try:
        result = upload(ctx, Upload(kind=kind, token="agent-" + ident))
    finally:
        incoming_upload.reset(slot)
    conn.execute("UPDATE ag_attachments SET material_id=?,status='promoted' WHERE id=?", (result.data["id"], ident))
    return result.data
