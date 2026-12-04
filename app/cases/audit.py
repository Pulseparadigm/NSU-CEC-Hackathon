"""Append-only audit trail (cases, work orders, ingest/scenario events)."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
from typing import Any, Optional

from app.api.timeutil import utcnow_iso
from app.db import get_as_of

AUDIT_COLUMNS = ["audit_id", "ts", "as_of", "actor", "entity_type", "entity_id", "action",
                 "from_status", "to_status", "details"]


def write_audit(conn: sqlite3.Connection, *, actor: str, entity_type: str, entity_id: str, action: str,
                from_status: Optional[str] = None, to_status: Optional[str] = None,
                details: Optional[dict[str, Any]] = None) -> int:
    cur = conn.execute(
        "INSERT INTO audit_log(ts, as_of, actor, entity_type, entity_id, action, from_status, to_status, details)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (utcnow_iso(), get_as_of(conn), actor, entity_type, entity_id, action, from_status, to_status,
         json.dumps(details or {}, ensure_ascii=False)),
    )
    return int(cur.lastrowid)


def list_audit(conn: sqlite3.Connection, entity_type: Optional[str] = None, entity_id: Optional[str] = None,
               limit: int = 500) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM audit_log WHERE 1=1", []
    if entity_type:
        sql += " AND entity_type=?"
        args.append(entity_type)
    if entity_id:
        sql += " AND entity_id=?"
        args.append(entity_id)
    sql += " ORDER BY audit_id DESC LIMIT ?"
    args.append(max(1, min(limit, 5000)))
    out = []
    for r in conn.execute(sql, args).fetchall():
        d = dict(r)
        d["details"] = json.loads(d["details"] or "{}")
        out.append(d)
    return out


def audit_csv(rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=AUDIT_COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({**{k: r.get(k) for k in AUDIT_COLUMNS},
                    "details": json.dumps(r.get("details") or {}, ensure_ascii=False)})
    return buf.getvalue()
