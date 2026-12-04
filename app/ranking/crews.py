"""Crew-limited scheduling (Member B, part of Role 4).

Takes candidate jobs with a priority (from fusion later) and the crews that are on shift, and suggests who
could do what. It never dispatches: every suggestion is marked `requires_human_confirmation`.

Rules: only crews with status 'available' whose shift covers the data clock count; a crew takes at most
max_jobs_per_shift jobs; higher priority first; a job needs a compatible crew type. Jobs that do not fit are
returned as 'waiting' with the reason.
"""
from __future__ import annotations

import sqlite3
from typing import Any

# job -> crew types that can do it. 'field_verification' by acoustic or pressure survey crews is Claude's draft.
JOB_CREW_TYPES = {
    "acoustic_survey": ["acoustic_survey"],
    "meter_audit": ["meter_audit"],
    "field_verification": ["acoustic_survey", "pressure_survey"],
}


def crews_on_shift(conn: sqlite3.Connection, as_of: str) -> list[dict[str, Any]]:
    """Crews that are available now. Others are returned with the reason they are not usable."""
    out = []
    for c in conn.execute("SELECT * FROM crews ORDER BY crew_id"):
        reason = None
        cap = c["max_jobs_per_shift"]
        capacity = int(cap) if isinstance(cap, (int, float)) and cap > 0 else 0
        if not as_of:
            reason = "no data clock"
        elif c["status"] != "available":
            reason = f"status is {c['status']}"
        elif not c["shift_start"] or not c["shift_end"]:
            reason = "no shift times"
        elif not (c["shift_start"] <= as_of < c["shift_end"]):
            reason = "outside shift hours"
        elif capacity == 0:
            reason = "no job capacity"
        out.append({"crew_id": c["crew_id"], "crew_type": c["crew_type"], "capacity": capacity,
                    "usable": reason is None, "unusable_reason": reason})
    return out


def schedule(candidates: list[dict[str, Any]], crews: list[dict[str, Any]]) -> dict[str, Any]:
    """candidates: [{dma_id, job, priority}]. Returns {'assigned': [...], 'waiting': [...], 'crews': [...]}."""
    usable = [dict(c, left=c["capacity"]) for c in crews if c["usable"]]
    assigned, waiting = [], []
    for cand in sorted((c for c in candidates if c.get("job")), key=lambda c: -c["priority"]):
        types = JOB_CREW_TYPES.get(cand["job"], [])
        fits = [c for c in usable if c["crew_type"] in types]
        if not fits:
            have = [c["crew_id"] for c in crews if c["crew_type"] in types]
            why = ("no " + "/".join(types).replace("_", " ") + " crew on shift"
                   + (f" (not usable: {', '.join(c['crew_id'] + ' ' + c['unusable_reason'] for c in crews if c['crew_type'] in types and not c['usable'])})" if have else ""))
            waiting.append({"dma_id": cand["dma_id"], "job": cand["job"], "priority": cand["priority"], "reason": why})
            continue
        free = [c for c in fits if c["left"] > 0]
        if not free:
            waiting.append({"dma_id": cand["dma_id"], "job": cand["job"], "priority": cand["priority"],
                            "reason": "waiting for crew: " + ", ".join(f"{c['crew_id']} is full ({c['capacity']}/{c['capacity']} jobs)" for c in fits)})
            continue
        free.sort(key=lambda c: (types.index(c["crew_type"]), -c["left"]))
        crew = free[0]
        crew["left"] -= 1
        assigned.append({"dma_id": cand["dma_id"], "job": cand["job"], "priority": cand["priority"],
                         "crew_id": crew["crew_id"], "slot": crew["capacity"] - crew["left"],
                         "requires_human_confirmation": True})
    return {"assigned": assigned, "waiting": waiting,
            "crews": [{"crew_id": c["crew_id"], "usable": c["usable"], "unusable_reason": c["unusable_reason"],
                       "capacity": c["capacity"]} for c in crews]}
