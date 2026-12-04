"""API, case workflow, resilience and scenario tests (Member C scope)."""
import json

from conftest import item

ACTOR = "Coordinator C-01"


# ---------------------------------------------------------------- ops
def test_health_ready_version(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["baseline_loaded"] is True and r.json()["dma_count"] == 8
    v = client.get("/version").json()
    assert v["policy_version"] and v["model_version"]


def test_metrics_exposed(client):
    client.get("/queue")
    body = client.get("/metrics").text
    for name in ("http_requests_total", "http_request_duration_seconds", "ingest_rows_total", "queue_build_seconds"):
        assert name in body


def test_ui_served(client):
    r = client.get("/ui/")
    assert r.status_code == 200 and "NRW Command" in r.text


# ---------------------------------------------------------------- ingest
def test_invalid_ingest_all_rejected_and_logged(client):
    rejects = [r for r in client.get("/ingest/rejects").json() if r["source"] == "invalid_ingest"]
    assert len(rejects) == 6
    reasons = " | ".join(r["reason"] for r in rejects)
    for expect in ("minimum of 0", "invalid UTC timestamp", "unknown DMA", "unknown_flag", "not of type 'number'",
                   "'dma_id' is a required property"):
        assert expect in reasons


def test_ingest_json_rows_validates(client):
    rows = [{"dma_id": "DMA-GUL-014", "ts": "2025-12-02T00:00:00Z", "metered_consumption_kl": "707",
             "night_flow_kl_h": "18.9", "inflow_kl": "745", "data_quality_flags": "ok"},
            {"dma_id": "DMA-GUL-014", "ts": "2025-12-02T00:00:00Z", "metered_consumption_kl": "-1",
             "night_flow_kl_h": "18.9", "inflow_kl": "745", "data_quality_flags": "stale|bogus"}]
    r = client.post("/ingest/dma_metrics", json={"rows": rows, "source": "test"}).json()
    assert r["accepted"] == 1 and r["rejected"] == 1
    assert "bogus" in r["rejects"][0]["reason"]


def test_ingest_csv_upload(client):
    csv_text = ("report_id,ts,channel,text,language,landmark,dma_id_hint,lat,lon,duplicate_of\n"
                "RPT-T1,2025-12-01T16:30:00Z,app,Mirpur e pani nai,en,Mirpur,,,,\n"
                "RPT-T2,2025-12-01T16:31:00Z,fax,bad channel,en,,,,,\n")
    r = client.post("/ingest/citizen_reports", files={"file": ("r.csv", csv_text.encode("utf-8"), "text/csv")}).json()
    assert r["accepted"] == 1 and r["rejected"] == 1
    review = client.get("/reports/review").json()
    assert any(x["report_id"] == "RPT-T1" for x in review)  # "Mirpur" alone is ambiguous -> review, not guessed


def test_unknown_kind_404(client):
    assert client.post("/ingest/nope", json={"rows": []}).status_code == 404


# ---------------------------------------------------------------- queue + scenarios
def test_queue_shape_and_baseline_patterns(client):
    q = client.get("/queue").json()
    assert len(q["items"]) == 8 and [i["rank"] for i in q["items"]] == list(range(1, 9))
    gul = item(q, "DMA-GUL-014")
    assert gul["pattern"] == "suspected_physical_loss" and gul["rank"] <= 2
    assert gul["factors"] and gul["evidence"] and gul["next_step"] and gul["explanation_en"]
    assert {r["role"] for r in gul["role_outputs"]} >= {"temporal", "hydraulic", "reports", "impact"}
    text = json.dumps(q).lower()
    assert "theft" not in text and "illegal" not in text  # safe wording


def test_scenario_b_report_flood_verification_first(client):
    r = client.post("/scenarios/B/replay")
    assert r.status_code == 200
    dhn = item(client.get("/queue").json(), "DMA-DHN-003")
    assert dhn["pattern"] == "report_cluster_unverified"
    assert dhn["review_required"] is True and dhn["confidence_band"] != "high"  # report-only: never high confidence
    assert "verif" in dhn["next_step"].lower()


def test_scenario_c_stale_pressure_degraded(client):
    before = item(client.get("/queue").json(), "DMA-GUL-014")
    client.post("/scenarios/C/replay")
    q = client.get("/queue").json()
    assert q["degraded"] is True
    gul, mdp = item(q, "DMA-GUL-014"), item(q, "DMA-MDP-007")
    assert gul["freshness"] == "stale" and gul["confidence"] <= 0.6 and gul["review_required"]  # team cap: stale <= 0.6
    assert mdp["freshness"] == "offline" and mdp["confidence"] <= 0.35 and mdp["review_required"]  # team cap: offline <= 0.35
    assert gul["rank_frozen_at"] == "2025-12-01T14:32:00Z"
    assert gul["priority_score"] == before["priority_score"]  # frozen, not recomputed on stale data
    # last known readings + original observation timestamp kept
    m = client.get("/dma/DMA-GUL-014").json()["metrics"][-1]
    assert m["source"] == "overlay_flags" and m["observed_at"] == "2025-12-01T00:00:00Z" and "stale" in m["data_quality_flags"]
    assert m["night_flow_kl_h"] == 21.5


def test_scenario_e_closes_linked_case_and_refreshes_rank(client):
    before = item(client.get("/queue").json(), "DMA-GUL-014")
    case = client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "assignee": "CREW-N1",
                                       "linked_wo_id": "WO-8831", "actor": ACTOR}).json()
    client.post("/scenarios/E/replay")
    after = item(client.get("/queue").json(), "DMA-GUL-014")
    assert after["priority_score"] < before["priority_score"]
    assert client.get(f"/cases/{case['case_id']}").json()["status"] == "closed"
    wo = next(w for w in client.get("/work_orders").json() if w["wo_id"] == "WO-8831")
    assert wo["status"] == "closed" and wo["assignee_role"] == "crew_lead_night"  # owner preserved
    audit = client.get("/audit", params={"entity_type": "work_order"}).json()
    assert audit[0]["details"]["resolution_code"] == "leak_repaired"


def test_unknown_scenario(client):
    assert client.post("/scenarios/Z/replay").status_code == 404


# ---------------------------------------------------------------- cases
def test_case_full_workflow_with_audit(client):
    r = client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "actor": ACTOR,
                                    "next_step": "Acoustic survey", "priority": "high"})
    assert r.status_code == 201
    case = r.json()
    cid = case["case_id"]
    assert case["status"] == "new" and case["owner"] == ACTOR and case["snapshot"]["rank"] >= 1
    steps = [({"action": "assign", "assignee": "CREW-N1"}, "assigned"),
             ({"action": "acknowledge"}, "acknowledged"),
             ({"action": "start"}, "in_progress"),
             ({"action": "escalate", "reason": "joint leak under road, needs excavation crew"}, "escalated"),
             ({"action": "resolve", "resolution_code": "leak_confirmed"}, "resolved"),
             ({"action": "close"}, "closed")]
    for body, expect in steps:
        res = client.post(f"/cases/{cid}/transition", json={**body, "actor": "Night crew lead CL-N1"})
        assert res.status_code == 200, res.text
        assert res.json()["status"] == expect
    full = client.get(f"/cases/{cid}").json()
    assert [a["action"] for a in full["audit"]] == ["create", "assign", "acknowledge", "start", "escalate", "resolve", "close"]
    assert all(a["actor"] and a["ts"] and a["as_of"] for a in full["audit"])
    csv_text = client.get("/audit", params={"format": "csv", "entity_id": cid}).text
    assert csv_text.splitlines()[0].startswith("audit_id,ts,as_of,actor") and "escalate" in csv_text


def test_case_owner_shown_in_queue(client):
    client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "assignee": "CREW-N1", "actor": ACTOR})
    gul = item(client.get("/queue").json(), "DMA-GUL-014")
    assert gul["case_owner"] == ACTOR and gul["case_status"] == "assigned"


def test_case_invalid_transitions(client):
    cid = client.post("/cases", json={"dma_id": "DMA-MDP-007", "owner": ACTOR, "actor": ACTOR}).json()["case_id"]
    assert client.post(f"/cases/{cid}/transition", json={"action": "close", "actor": ACTOR}).status_code == 409
    assert client.post(f"/cases/{cid}/transition", json={"action": "assign", "actor": ACTOR}).status_code == 422
    assert client.post(f"/cases/{cid}/transition", json={"action": "escalate", "actor": ACTOR}).status_code == 422
    assert client.post(f"/cases/{cid}/transition", json={"action": "fly", "actor": ACTOR}).status_code == 422
    # duplicate open case for the same DMA
    assert client.post("/cases", json={"dma_id": "DMA-MDP-007", "owner": ACTOR, "actor": ACTOR}).status_code == 409
    assert client.post("/cases", json={"dma_id": "DMA-XXX-999", "owner": ACTOR, "actor": ACTOR}).status_code == 404
    assert client.post("/cases", json={"dma_id": "bad", "owner": ACTOR, "actor": ACTOR}).status_code == 422
    assert client.get("/cases/CASE-9999").status_code == 404


def test_crew_capacity_respected(client):
    q = client.get("/queue").json()
    n1 = [i for i in q["items"] if (i["recommended_crew"] or "").startswith("CREW-N1")]
    assert len(n1) <= 2  # CREW-N1 max_jobs_per_shift = 2


# ---------------------------------------------------------------- resilience
def test_role_down_fuses_remaining(client):
    client.post("/admin/resilience", json={"disabled_roles": ["reports"]})
    q = client.get("/queue").json()
    assert q["disabled_roles"] == ["reports"] and q["degraded"]
    gul = item(q, "DMA-GUL-014")
    assert gul["review_required"] and any(r["role"] == "reports" and r["status"] == "down" for r in gul["role_outputs"])
    assert all(f["name"] != "reports" for f in gul["factors"])
    assert client.post("/admin/resilience", json={"disabled_roles": ["nonsense"]}).status_code == 400


def test_fusion_down_fallback_ranker(client):
    client.post("/admin/resilience", json={"fusion_down": True})
    q = client.get("/queue").json()
    assert q["ranker"] == "fallback" and all(i["review_required"] for i in q["items"])


def test_db_readonly_serves_snapshot_and_blocks_writes(client):
    client.get("/queue")
    client.post("/admin/resilience", json={"db_readonly": True})
    q = client.get("/queue").json()
    assert q["served_from_snapshot"] and q["degraded"] and len(q["items"]) == 8
    r = client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "actor": ACTOR})
    assert r.status_code == 503
    assert client.post("/scenarios/B/replay").status_code == 503
    client.post("/admin/resilience", json={"db_readonly": False})
    assert client.get("/queue").json()["served_from_snapshot"] is False


def test_fusion_exception_degrades_to_fallback(client, monkeypatch):
    from app.api import pipeline

    def boom(conn, as_of, disabled):
        raise RuntimeError("model crashed")
    real = pipeline._external
    monkeypatch.setattr(pipeline, "_external", lambda m, f: boom if (m, f) == ("app.fusion", "build_queue") else real(m, f))
    client.app.state.queue.invalidate()  # startup warmed the cache with a real fusion queue
    q = client.get("/queue").json()
    assert q["ranker"] == "fallback" and all(i["review_required"] for i in q["items"])
    assert any("Fusion layer error" in r for r in q["degraded_reasons"])


# ---------------------------------------------------------------- field outcomes (labels for later learning)
def _case_in_progress(client):
    cid = client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "actor": ACTOR}).json()["case_id"]
    for body in ({"action": "assign", "assignee": "CREW-N1"}, {"action": "start"}):
        assert client.post(f"/cases/{cid}/transition", json={**body, "actor": ACTOR}).status_code == 200
    return cid


def test_resolve_accepts_only_the_four_confirmed_outcomes(client):
    cid = _case_in_progress(client)
    for bad in ("leak_repaired", "fixed", "LEAK_CONFIRMED"):
        r = client.post(f"/cases/{cid}/transition", json={"action": "resolve", "resolution_code": bad, "actor": ACTOR})
        assert r.status_code == 422 and "leak_confirmed" in r.text
    assert client.get(f"/cases/{cid}").json()["status"] == "in_progress"
    for ok in ("leak_confirmed",):
        assert client.post(f"/cases/{cid}/transition",
                           json={"action": "resolve", "resolution_code": ok, "actor": ACTOR}).status_code == 200


def test_case_keeps_role_scores_and_versions_from_alert_time(client):
    snap = client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "actor": ACTOR}).json()["snapshot"]
    assert set(snap["role_scores"]) <= {"temporal", "hydraulic", "reports", "impact"} and snap["role_scores"]
    assert all(0 <= v["score"] <= 1 for v in snap["role_scores"].values())
    assert snap["policy_version"] and snap["model_version"] and snap["factors"]


def test_outcomes_export_gives_one_labelled_row_per_resolved_case(client):
    cid = _case_in_progress(client)
    assert client.get("/outcomes").json() == []                       # nothing resolved yet
    client.post(f"/cases/{cid}/transition", json={"action": "resolve", "resolution_code": "no_leak_found", "actor": ACTOR})
    rows = client.get("/outcomes").json()
    assert len(rows) == 1 and rows[0]["case_id"] == cid and rows[0]["outcome"] == "no_leak_found"
    assert rows[0]["temporal_score"] is not None and rows[0]["policy_version"]
    csv_text = client.get("/outcomes", params={"format": "csv"}).text
    assert csv_text.splitlines()[0].startswith("case_id,dma_id,outcome") and cid in csv_text

# ---------------------------------------------------------------- Bangla sample alert
def _has_bangla(text: str) -> bool:
    return any("ঀ" <= ch <= "৿" for ch in text or "")


def test_bangla_alert_present_for_flagged_areas_and_absent_for_normal(client):
    q = client.get("/queue").json()
    gul = item(q, "DMA-GUL-014")
    assert _has_bangla(gul["alert_bn"]) and "১৭%" in gul["alert_bn"]   # night flow +17%, Bangla digits
    assert "confirmed" not in gul["alert_bn"].lower()
    assert item(q, "DMA-JTR-002")["alert_bn"] is None                  # nothing unusual -> no alert


def test_bangla_alert_quotes_report_counts_in_scenario_b(client):
    client.post("/scenarios/B/replay")
    dhn = item(client.get("/queue").json(), "DMA-DHN-003")
    assert "১০টি" in dhn["alert_bn"] and "৬টি" in dhn["alert_bn"]       # 10 posts, 6 unique messages


# ---------------------------------------------------------------- ONE list of case outcomes (backend = UI = scenario E)
def test_the_ui_outcome_list_is_the_backend_list():
    import re
    from pathlib import Path
    from app.contracts import CASE_OUTCOMES
    js = (Path(__file__).resolve().parent.parent / "app" / "ui" / "app.js").read_text(encoding="utf-8")
    block = re.search(r"const RESOLUTION = \{(.*?)\};", js, re.S).group(1)
    assert set(re.findall(r"(\w+):\s*\"", block)) == set(CASE_OUTCOMES)


def test_scenario_e_closes_the_linked_case_with_an_allowed_outcome_and_it_is_exported(client):
    from app.contracts import CASE_OUTCOMES
    case = client.post("/cases", json={"dma_id": "DMA-GUL-014", "owner": ACTOR, "assignee": "CREW-N1",
                                       "linked_wo_id": "WO-8831", "actor": ACTOR}).json()
    client.post("/scenarios/E/replay")
    closed = client.get(f"/cases/{case['case_id']}").json()
    assert closed["status"] == "closed" and closed["resolution_code"] in CASE_OUTCOMES   # leak_repaired -> leak_confirmed
    assert [r["outcome"] for r in client.get("/outcomes").json()] == [closed["resolution_code"]]
    audit = client.get("/audit", params={"entity_type": "case", "entity_id": case["case_id"]}).json()
    assert any(a["details"].get("resolution_code") == "leak_repaired" for a in audit)   # the original code is kept in the audit


def test_work_order_codes_map_to_outcomes_without_guessing():
    from app.contracts import case_outcome_from_work_order as m
    assert m("leak_repaired") == "leak_confirmed" and m("meter_replaced") is None and m(None) is None
