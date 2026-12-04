"""Case workflow: new -> assigned -> acknowledged -> in_progress -> resolved -> closed, with escalation.

Every change writes an audit record (who, when on wall clock + data clock, from -> to, reason).
Cases are human-owned: nothing here dispatches a crew; `assignee` records who a human sent it to.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from app.api.timeutil import utcnow_iso
from app.cases.audit import write_audit
from app.contracts import Case, CaseCreate, CaseTransition
from app.db import bump_data_version, get_as_of

# action -> (allowed from-statuses, to-status)
TRANSITIONS: dict[str, tuple[set[str], str]] = {
    "assign": ({"new", "assigned", "acknowledged", "escalated"}, "assigned"),
    "acknowledge": ({"assigned"}, "acknowledged"),
    "start": ({"assigned", "acknowledged", "escalated"}, "in_progress"),
    "escalate": ({"new", "assigned", "acknowledged", "in_progress"}, "escalated"),
    "resolve": ({"in_progress", "escalated", "acknowledged"}, "resolved"),
    "close": ({"resolved"}, "closed"),
    "reopen": ({"resolved", "closed"}, "in_progress"),
}
REQUIRES = {"assign": "assignee", "escalate": "reason", "resolve": "resolution_code"}


class CaseError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def allowed_actions(status: str) -> list[str]:
    return [a for a, (src, _) in TRANSITIONS.items() if status in src]


def _row_to_case(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["snapshot"] = json.loads(d.get("snapshot") or "{}")
    d["allowed_actions"] = allowed_actions(d["status"])
    return d


def _next_id(conn: sqlite3.Connection) -> str:
    n = conn.execute("SELECT COUNT(*) FROM cases").fetchone()[0] + 1
    while conn.execute("SELECT 1 FROM cases WHERE case_id=?", (f"CASE-{n:04d}",)).fetchone():
        n += 1
    return f"CASE-{n:04d}"


def create_case(conn: sqlite3.Connection, req: CaseCreate, snapshot: Optional[dict] = None) -> dict[str, Any]:
    if not conn.execute("SELECT 1 FROM dma_master WHERE dma_id=?", (req.dma_id,)).fetchone():
        raise CaseError(404, f"unknown DMA {req.dma_id}")
    if req.linked_wo_id and not conn.execute("SELECT 1 FROM work_orders WHERE wo_id=?", (req.linked_wo_id,)).fetchone():
        raise CaseError(404, f"unknown work order {req.linked_wo_id}")
    dup = conn.execute("SELECT case_id FROM cases WHERE dma_id=? AND status NOT IN ('resolved','closed')",
                       (req.dma_id,)).fetchone()
    if dup:
        raise CaseError(409, f"{req.dma_id} already has open case {dup['case_id']}")
    now, as_of = utcnow_iso(), get_as_of(conn)
    case_id = _next_id(conn)
    status = "assigned" if req.assignee else "new"
    title = req.title or f"Investigate {req.dma_id}"
    conn.execute("INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (case_id, req.dma_id, title, status, req.owner, req.assignee, req.next_step, req.priority,
                  req.linked_wo_id, None, json.dumps(snapshot or {}, ensure_ascii=False), now, now, as_of))
    write_audit(conn, actor=req.actor, entity_type="case", entity_id=case_id, action="create",
                from_status=None, to_status="new",
                details={"owner": req.owner, "dma_id": req.dma_id, "next_step": req.next_step,
                         "priority": req.priority, "notes": req.notes, "linked_wo_id": req.linked_wo_id,
                         "queue_snapshot": snapshot or {}})
    if req.assignee:
        write_audit(conn, actor=req.actor, entity_type="case", entity_id=case_id, action="assign",
                    from_status="new", to_status="assigned", details={"assignee": req.assignee})
    bump_data_version(conn)
    conn.commit()
    return get_case(conn, case_id)


def get_case(conn: sqlite3.Connection, case_id: str) -> dict[str, Any]:
    r = conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    if r is None:
        raise CaseError(404, f"case {case_id} not found")
    return _row_to_case(r)


def list_cases(conn: sqlite3.Connection, status: Optional[str] = None, dma_id: Optional[str] = None) -> list[dict]:
    sql, args = "SELECT * FROM cases WHERE 1=1", []
    if status:
        sql += " AND status=?"
        args.append(status)
    if dma_id:
        sql += " AND dma_id=?"
        args.append(dma_id)
    return [_row_to_case(r) for r in conn.execute(sql + " ORDER BY updated_at DESC, case_id DESC", args)]


def transition(conn: sqlite3.Connection, case_id: str, req: CaseTransition) -> dict[str, Any]:
    case = get_case(conn, case_id)
    src, dst = TRANSITIONS[req.action]
    if case["status"] not in src:
        raise CaseError(409, f"cannot {req.action} a case in status {case['status']}; "
                             f"allowed: {', '.join(allowed_actions(case['status'])) or 'none'}")
    need = REQUIRES.get(req.action)
    if need and not getattr(req, need):
        raise CaseError(422, f"action {req.action} requires {need}")
    updates: dict[str, Any] = {"status": dst, "updated_at": utcnow_iso()}
    for f in ("assignee", "owner", "next_step", "resolution_code"):
        if getattr(req, f):
            updates[f] = getattr(req, f)
    sets = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE cases SET {sets} WHERE case_id=?", (*updates.values(), case_id))
    write_audit(conn, actor=req.actor, entity_type="case", entity_id=case_id, action=req.action,
                from_status=case["status"], to_status=dst,
                details={k: v for k, v in req.model_dump().items() if v and k not in ("action", "actor")})
    bump_data_version(conn)
    conn.commit()
    return get_case(conn, case_id)
