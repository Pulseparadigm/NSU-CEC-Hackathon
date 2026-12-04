"""Shared contracts between the three workstreams (agreed at T+0:00-0:45).

Changing anything here affects everyone: announce it in the group chat first.

Plug-in points the API calls (app/api/pipeline.py). Each is optional; until it exists the
API uses its built-in fallback pipeline (app/api/fallback.py) so nobody waits on anybody.

  Member A  app.ingest.load_baseline(conn, data_dir: Path) -> IngestReport | dict
            app.ingest.ingest_rows(conn, kind: str, rows: list[dict], source: str) -> IngestReport | dict
            app.ingest.replay_scenario(conn, data_dir: Path, scenario_id: str) -> IngestReport | dict
  Member B  app.fusion.build_queue(conn, as_of: str | None, disabled_roles: set[str]) -> list[QueueItem | dict]

`conn` is a sqlite3.Connection with row_factory=sqlite3.Row on the schema in app/db.py.
Writers must call app.db.bump_data_version(conn) after changing data (invalidates the queue cache).
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

# Confirmed by the user: the only allowed outcomes when a case is resolved. They are the labels a utility
# would later use to check and re-fit the rules (see GET /outcomes). Free text is rejected.
CASE_OUTCOMES = ("leak_confirmed", "no_leak_found", "billing_error", "false_alarm")


def case_outcome_from_work_order(code: str | None) -> str | None:
    """Work orders use the data pack's own codes (e.g. 'leak_repaired'); a case may only hold one of CASE_OUTCOMES.
    A repaired leak is a confirmed leak; any other code is not guessed (None = no label)."""
    return "leak_confirmed" if (code or "").endswith("repaired") else None
POLICY_VERSION = "fusion_v1"
MODEL_VERSION = "roles-0.1"

RoleName = Literal["temporal", "hydraulic", "reports", "impact"]
ROLE_NAMES: tuple[str, ...] = ("temporal", "hydraulic", "reports", "impact")
Freshness = Literal["live", "stale", "offline", "unknown"]

# Safe-wording pattern labels (never "theft", never "confirmed").
Pattern = Literal[
    "suspected_physical_loss",
    "billing_artifact",
    "report_cluster_unverified",
    "demand_surge",
    "multi_cause",
    "pressure_stress",
    "normal",
    "insufficient_data",
]
PATTERN_LABELS: dict[str, str] = {
    "suspected_physical_loss": "Suspected physical loss - needs verification",
    "billing_artifact": "Likely billing/data artifact - not a leak signal",
    "report_cluster_unverified": "Report cluster - metrics flat, verify first",
    "demand_surge": "Demand surge - unusual pattern, not a leak signal",
    "multi_cause": "Multiple causes - suspected loss plus demand surge",
    "pressure_stress": "Pressure stress - unusual pattern",
    "normal": "No unusual pattern",
    "insufficient_data": "Insufficient data - needs review",
}


class Evidence(BaseModel):
    label: str
    value: Any = None
    unit: Optional[str] = None
    source: Optional[str] = None  # table/file + id, e.g. "dma_metrics 2025-12-01", "WO-8831"
    note: Optional[str] = None


class RoleOutput(BaseModel):
    """Output of one intelligence role for one DMA."""
    dma_id: str
    role: str
    score: float = Field(ge=0, le=1)
    evidence: list[Evidence] = []
    freshness: Freshness = "unknown"
    confidence: float = Field(ge=0, le=1)
    as_of: Optional[str] = None
    pattern: Optional[str] = None
    status: Literal["ok", "down", "no_data"] = "ok"


class Factor(BaseModel):
    """One explicit ranking factor (shown as a chip in the UI)."""
    name: str
    contribution: float  # weighted contribution to priority_score
    weight: float
    raw: Optional[float] = None
    detail: Optional[str] = None


class QueueItem(BaseModel):
    rank: int = 0
    dma_id: str
    dma_name: str = ""
    priority_score: float = Field(ge=0, le=1)
    pattern: str
    pattern_label: str = ""
    confidence: float = Field(ge=0, le=1)
    confidence_band: Literal["low", "medium", "high"] = "low"
    review_required: bool = True
    freshness: Freshness = "unknown"
    rank_frozen_at: Optional[str] = None
    factors: list[Factor] = []
    evidence: list[Evidence] = []
    role_outputs: list[RoleOutput] = []
    next_step: str = "Needs verification by a human"
    recommended_crew: Optional[str] = None
    caveats: list[str] = []
    alternatives: list[str] = []
    human_decisions: list[str] = []
    explanation_en: str = ""
    alert_bn: Optional[str] = None
    # filled by the API, not by fusion:
    case_id: Optional[str] = None
    case_status: Optional[str] = None
    case_owner: Optional[str] = None


class QueueResponse(BaseModel):
    as_of: Optional[str]
    generated_at: str
    policy_version: str = POLICY_VERSION
    model_version: str = MODEL_VERSION
    ranker: Literal["fusion", "builtin", "fallback"]  # builtin = app/api ranker while app.fusion is absent
    degraded: bool = False
    degraded_reasons: list[str] = []
    disabled_roles: list[str] = []
    served_from_snapshot: bool = False
    snapshot_taken_at: Optional[str] = None
    items: list[QueueItem]


class RejectRow(BaseModel):
    row_number: int
    reason: str
    raw: dict[str, Any] = {}


class IngestReport(BaseModel):
    kind: str
    source: str = "original"
    accepted: int = 0
    rejected: int = 0
    rejects: list[RejectRow] = []
    notes: list[str] = []


# ---------------- cases ----------------
CaseStatus = Literal["new", "assigned", "acknowledged", "in_progress", "escalated", "resolved", "closed"]
CaseAction = Literal["assign", "acknowledge", "start", "escalate", "resolve", "close", "reopen"]


class CaseCreate(BaseModel):
    dma_id: str = Field(pattern=r"^DMA-[A-Z]{3}-[0-9]{3}$")
    title: Optional[str] = Field(default=None, max_length=200)
    owner: str = Field(min_length=1, max_length=80)  # control-room person accountable for the case
    assignee: Optional[str] = Field(default=None, max_length=80)  # crew / role it is sent to
    next_step: Optional[str] = Field(default=None, max_length=300)
    priority: Literal["low", "medium", "high"] = "medium"
    linked_wo_id: Optional[str] = Field(default=None, max_length=40)
    actor: str = Field(min_length=1, max_length=80)
    notes: Optional[str] = Field(default=None, max_length=1000)


class CaseTransition(BaseModel):
    action: CaseAction
    actor: str = Field(min_length=1, max_length=80)
    assignee: Optional[str] = Field(default=None, max_length=80)
    owner: Optional[str] = Field(default=None, max_length=80)
    next_step: Optional[str] = Field(default=None, max_length=300)
    reason: Optional[str] = Field(default=None, max_length=1000)
    resolution_code: Optional[str] = Field(default=None, max_length=60)


class Case(BaseModel):
    case_id: str
    dma_id: str
    title: str
    status: CaseStatus
    owner: str
    assignee: Optional[str]
    next_step: Optional[str]
    priority: str
    linked_wo_id: Optional[str]
    resolution_code: Optional[str]
    snapshot: dict[str, Any] = {}  # queue item summary when the case was opened
    created_at: str
    updated_at: str
    as_of: Optional[str]


class AuditEntry(BaseModel):
    audit_id: int
    ts: str  # wall clock
    as_of: Optional[str]  # data clock
    actor: str
    entity_type: str
    entity_id: str
    action: str
    from_status: Optional[str]
    to_status: Optional[str]
    details: dict[str, Any] = {}
