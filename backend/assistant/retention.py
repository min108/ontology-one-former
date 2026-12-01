"""Remove private conversation content while retaining the time-limited business execution record."""

import os
from contextlib import closing
from datetime import UTC, datetime, timedelta

from backend import db, storage
from backend.assistant import attachments, store
from backend.core.errors import ApiError
from backend.security.context import require_context

RUNS = "(SELECT id FROM ag_runs WHERE conversation_id=?)"
IDLE = "((retention_until IS NULL AND updated_at<=?) OR retention_until<=?)"
CLOSED = (
    "NOT EXISTS (SELECT 1 FROM ag_runs r WHERE r.conversation_id=c.id "
    "AND r.status IN ('queued','running','waiting_user'))"
)


def redact(conn: db.Connection, cid: str) -> None:
    """Caller has locked the archived or idle conversation and rechecked that no work is live."""
    conn.execute("DELETE FROM ag_messages WHERE conversation_id=?", (cid,))
    conn.execute("DELETE FROM ag_analysis_handles WHERE conversation_id=?", (cid,))
    conn.execute("DELETE FROM ag_pending_actions WHERE run_id IN " + RUNS, (cid,))
    conn.execute("DELETE FROM ag_events WHERE type='message.delta' AND run_id IN " + RUNS, (cid,))
    conn.execute("UPDATE ag_steps SET title='',result_enc=NULL WHERE run_id IN " + RUNS, (cid,))
    conn.execute("UPDATE ag_receipts SET spec_enc=?,sources='[]' WHERE run_id IN " + RUNS, (b"", cid))
    conn.execute("UPDATE jobs SET message='',result='{}' WHERE kind='agent_run' AND id IN " + RUNS, (cid,))
    conn.execute("UPDATE ag_runs SET plan=NULL,stage_message=NULL WHERE conversation_id=?", (cid,))
    # Remove every identifying file label now. Opaque attachment IDs remain until the files are gone.
    conn.execute(
        "UPDATE ag_attachments SET filename='',media_type='',size_bytes=0,sha256='',text_path=NULL,"
        "table_path=NULL,material_id=NULL,status='erasing' WHERE conversation_id=?",
        (cid,),
    )
    conn.execute(
        "UPDATE ag_conversations SET status='erasing',title='',summary_enc=NULL,context=NULL,preauth=NULL WHERE id=?",
        (cid,),
    )


def finish(cid: str) -> None:
    """A failed disk operation leaves a private, inaccessible cleanup record for the next attempt."""
    with closing(db.connect()) as conn, conn:
        if not conn.execute(
            "SELECT id FROM ag_conversations WHERE id=? AND status='erasing' FOR UPDATE", (cid,)
        ).fetchone():
            return
        for row in conn.execute("SELECT id FROM ag_attachments WHERE conversation_id=?", (cid,)).fetchall():
            storage.assert_storage_write()
            try:
                attachments.location(row["id"]).unlink(missing_ok=True)
            except OSError as error:
                raise ApiError("RUNTIME_UNAVAILABLE", "会话内容已移除。私有附件暂时无法清理，后台将重试。") from error
        conn.execute("DELETE FROM ag_attachments WHERE conversation_id=?", (cid,))
        conn.execute("DELETE FROM ag_conversations WHERE id=?", (cid,))


def clean() -> None:
    now = datetime.now(UTC)
    days = int(os.getenv("ONTOLOGY_CONVERSATION_RETENTION_DAYS", "180"))
    if days < 1:
        raise ValueError("会话留存天数须为正整数。")
    bounds = ((now - timedelta(days=days)).isoformat(), now.isoformat())
    with closing(db.connect()) as conn:
        with conn:
            candidates = [
                r[0]
                for r in conn.execute(
                    "SELECT c.id FROM ag_conversations c WHERE c.status='erasing' OR (" + IDLE + " AND " + CLOSED + ")",
                    bounds,
                )
            ]
        pending = None
        for cid in candidates:
            with conn:
                row = conn.execute("SELECT status FROM ag_conversations WHERE id=? FOR UPDATE", (cid,)).fetchone()
                if not row:
                    continue
                if row["status"] != "erasing":
                    if not conn.execute(
                        "SELECT 1 FROM ag_conversations c WHERE c.id=? AND " + IDLE + " AND " + CLOSED, (cid, *bounds)
                    ).fetchone():
                        continue
                    redact(conn, cid)
            try:
                finish(cid)
            except ApiError as error:
                if error.code != "RUNTIME_UNAVAILABLE":
                    raise
                pending = error
        purge_metadata(conn, (now - timedelta(days=365)).isoformat())
        if pending:
            raise pending


def purge_metadata(conn: db.Connection, cutoff: str) -> None:
    # The encrypted conversation retains its message tokens. Old browser submissions cannot re-execute a write.
    tenant = require_context().tenant_id
    queue = store.queue_table()
    with conn:
        old = conn.execute(
            "SELECT id,conversation_id FROM ag_runs WHERE finished_at<=? "
            "AND status IN ('completed','partial','failed','cancelled','expired')",
            (cutoff,),
        ).fetchall()
    for item in old:
        rid = item["id"]
        with conn:
            conn.execute("SELECT id FROM ag_conversations WHERE id=? FOR UPDATE", (item["conversation_id"],)).fetchone()
            if not conn.execute(
                "SELECT id FROM ag_runs WHERE id=? AND finished_at<=? "
                "AND status IN ('completed','partial','failed','cancelled','expired') FOR UPDATE",
                (rid, cutoff),
            ).fetchone():
                continue
            for table in ("ag_events", "ag_steps", "ag_receipts", "ag_pending_actions"):
                conn.execute(f"DELETE FROM {table} WHERE run_id=?", (rid,))
            conn.execute("DELETE FROM jobs WHERE id=? AND kind='agent_run'", (rid,))
            conn.execute("DELETE FROM " + queue + " WHERE job_id=? AND tenant_id=? AND kind='agent_run'", (rid, tenant))
            conn.execute("DELETE FROM ag_runs WHERE id=?", (rid,))
