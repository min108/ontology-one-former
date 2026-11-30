"""Preview and apply a bounded CSV/XLSX workforce roster under a single authorized control transaction."""

import base64
import binascii
import csv
import hashlib
import io
import json
import re
import secrets
import time
import zipfile
from typing import Literal
from xml.etree.ElementTree import ParseError

from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import Field

from backend import db
from backend.core.errors import StrictModel
from backend.security import directory, store
from backend.security.context import Principal
from backend.security.idp import handoff, workforce

COLUMNS = ("工号", "姓名", "机构", "部门", "岗位", "在职状态")
EMPLOYMENT = {
    "在职": "active",
    "离职": "left",
    "调出": "transferred",
    "active": "active",
    "left": "left",
    "transferred": "transferred",
}


class RosterImport(StrictModel):
    action: Literal["preview", "apply"]
    format: Literal["csv", "xlsx"]
    content: str = Field(min_length=1, max_length=700000)
    preview_hash: str = Field(default="", max_length=64)
    confirm: bool = False


def rows(body: RosterImport) -> list[dict]:
    try:
        raw = base64.b64decode(body.content, validate=True)
        if body.format == "csv":
            try:
                source = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                source = raw.decode("gb18030")
            lines = list(csv.reader(io.StringIO(source, newline=""), strict=True))
        else:
            with zipfile.ZipFile(io.BytesIO(raw)) as package:
                files = package.infolist()
                if len(files) > 200 or sum(f.file_size for f in files) > 5_000_000:
                    raise ValueError("sheet size")
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
            try:
                sheet = book.active
                if (sheet.max_column or 0) > len(COLUMNS) or (sheet.max_row or 0) > 1001:
                    raise ValueError("sheet bounds")
                lines = []
                for line in sheet.values:
                    if len(lines) > 1000 or len(line) > len(COLUMNS):
                        raise ValueError("sheet bounds")
                    lines.append(["" if v is None else str(v) for v in line])
            finally:
                book.close()
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        binascii.Error,
        csv.Error,
        zipfile.BadZipFile,
        ParseError,
        InvalidFileException,
    ) as error:
        raise HTTPException(422, "无法读取人员清单，请使用六列 CSV 或 Excel 文件。") from error
    if not lines or len(lines) > 1001 or len(lines[0]) != len(COLUMNS) or {c.strip() for c in lines[0]} != set(COLUMNS):
        raise HTTPException(422, "清单表头须含工号、姓名、机构、部门、岗位、在职状态，每次最多一千人。")
    labels = [c.strip() for c in lines[0]]
    records = []
    numbers = set()
    for index, line in enumerate(lines[1:], 2):
        if not any(str(v).strip() for v in line):
            continue
        data = dict(zip(labels, (cell.strip() for cell in line), strict=False))
        if (
            len(line) != 6
            or not data.get("姓名")
            or not data.get("机构")
            or data.get("在职状态") not in EMPLOYMENT
            or not re.fullmatch(r"[\w.-]{1,64}", data.get("工号", ""))
            or len(data["姓名"]) > 120
            or any(len(v) > 255 for v in data.values())
            or data["工号"].casefold() in numbers
        ):
            raise HTTPException(422, f"第 {index} 行有重复工号、缺项或无效字段，请核对原表。")
        numbers.add(data["工号"].casefold())
        records.append(
            {
                "number": data["工号"],
                "name": data["姓名"],
                "tenant": data["机构"],
                "department": data["部门"],
                "position": data["岗位"],
                "employment": EMPLOYMENT[data["在职状态"]],
            }
        )
    if not records:
        raise HTTPException(422, "清单中没有人员记录。")
    return sorted(records, key=lambda r: r["number"])


def process(actor: Principal, body: RosterImport) -> dict:
    actor = store.require_admin(actor)
    workforce.authorize(actor, actor.home_tenant_id)
    supplied = rows(body)
    with directory.directory_lock(), store.authorized_control_connection(actor) as conn, conn.cursor() as cur:
        operations = []
        for person in supplied:
            tenant = workforce.formal_tenant(cur, person["tenant"])
            workforce.authorize(actor, tenant["id"])
            person["tenant"] = tenant["id"]
            old = workforce.employee(cur, person["number"])
            assigned = []
            if old:
                workforce.authorize(actor, old["home_tenant_id"])
                if old["is_superadmin"] or old["user_id"] == actor.user_id:
                    raise HTTPException(403, "本人和应急平台管理员须通过独立账号管理流程办理。")
            if person["employment"] != "active":
                if not old:
                    raise HTTPException(422, "清单包含尚未登记的离职或调出人员，请核对工号。")
                former = workforce.formal_tenant(cur, old["home_tenant_id"])
                assigned = handoff.responsibilities(cur, former, old["user_id"])
                action = "disable" if old["employment"] != person["employment"] or old["is_active"] else "unchanged"
            elif not old:
                action = "create"
            elif old["employment"] == "active" and not old["is_active"]:
                # A security administrator's independent suspension survives ordinary HR updates.
                action = "suspended"
            else:
                previous = (
                    old["display_name"],
                    old["home_tenant_id"],
                    old["dept_snapshot"],
                    old["position_snapshot"],
                    old["employment"],
                )
                new = (person["name"], person["tenant"], person["department"], person["position"], person["employment"])
                action = "update" if new != previous else "unchanged"
                if old["home_tenant_id"] != person["tenant"]:
                    former = workforce.formal_tenant(cur, old["home_tenant_id"])
                    assigned = handoff.responsibilities(cur, former, old["user_id"])
                    if assigned:
                        raise HTTPException(409, "跨机构调动前请先移交原机构的在办事项。")
            operations.append((person, old, action, assigned))
        digest = hashlib.sha256(
            json.dumps(
                [
                    (
                        p,
                        None if old is None else [old["user_id"], old["auth_version"], old["updated_at"]],
                        action,
                        [(a["kind"], a["id"]) for a in pending],
                    )
                    for p, old, action, pending in operations
                ],
                ensure_ascii=False,
                sort_keys=True,
            ).encode()
        ).hexdigest()
        result = {
            "preview_hash": digest,
            "items": [{**p, "action": action, "pending": len(pending)} for p, _, action, pending in operations],
        }
        if body.action == "preview":
            return result
        if not body.confirm or not secrets.compare_digest(body.preview_hash, digest):
            raise HTTPException(409, "人员清单或现有账户状态已改变，请重新预览并确认。")
        for p, old, action, pending in operations:
            if action in {"unchanged", "suspended"}:
                continue
            if action == "create":
                uid = workforce.create(
                    cur, p["number"], p["name"], p["tenant"], p["department"], p["position"], actor.user_id
                )
            else:
                uid = old["user_id"]
                home = old["home_tenant_id"] if action == "disable" else p["tenant"]
                cur.execute(
                    "UPDATE sec_users SET display_name=%s,home_tenant_id=%s,is_active=%s,"
                    "auth_version=auth_version+1,updated_at=%s WHERE id=%s",
                    (p["name"], home, int(action != "disable"), time.time(), uid),
                )
                cur.execute(
                    "UPDATE sec_user_identities SET dept_snapshot=%s,position_snapshot=%s,employment=%s,"
                    "handoff_pending=%s,updated_at=%s WHERE user_id=%s",
                    (p["department"], p["position"], p["employment"], int(bool(pending)), db.now(), uid),
                )
                if home != old["home_tenant_id"]:
                    cur.execute("DELETE FROM sec_grants WHERE user_id=%s", (uid,))
                    cur.execute("UPDATE sec_users SET role='analyst',duties=JSON_ARRAY() WHERE id=%s", (uid,))
                    store._default_grants(cur, uid, home, actor.user_id)
                if action == "disable" or home != old["home_tenant_id"]:
                    handoff.retire_memberships(cur, workforce.formal_tenant(cur, old["home_tenant_id"]), uid)
                workforce.invalidate(cur, uid)
            store._audit(
                cur, actor, "workforce_" + action, uid, "success", {"institution": p["tenant"], "pending": len(pending)}
            )
        return {**result, "applied": True}
