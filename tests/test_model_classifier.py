"""The optional MuRIL second opinion in Role 3: off by default, hybrid rule when on, safe fallback on any error."""
import pytest

from app.ingest import connect, rebuild
from app.roles.reports import model_classifier as mc
from app.roles.reports import role3
from app.roles.reports.lexicon import classify

UTT = "DMA-UTT-011"
AS_OF = "2025-12-01T18:00:00Z"
MISSED = "tap e ekdom kichu ashe na bondho"            # a wording the keyword rules do not catch


@pytest.fixture()
def conn():
    c = connect(":memory:")
    rebuild(c, history=False)
    yield c
    c.close()


def fake_model(monkeypatch, preds):
    monkeypatch.setattr(mc, "enabled", lambda: True)
    monkeypatch.setattr(mc, "predict_many", lambda texts, batch=32: [preds(t) for t in texts])


def test_off_by_default_the_classifier_is_exactly_the_keyword_rules(monkeypatch):
    monkeypatch.delenv("COMPLAINT_MODEL", raising=False)
    texts = ["Low pressure near Beribadh WASA line", "dry season is here", MISSED]
    out, status = mc.classify_many(texts)
    assert [(c.kind, c.subtype) for c in out] == [(classify(t).kind, classify(t).subtype) for t in texts]
    assert status == {"classifier": "rules", "model_used": 0, "model_changed": 0}


def test_switch_on_without_a_trained_model_still_uses_the_rules(monkeypatch):
    monkeypatch.setenv("COMPLAINT_MODEL", "muril")
    monkeypatch.setattr(mc, "available", lambda: False)
    assert mc.classify_many(["no water"])[1]["classifier"] == "rules"


def test_model_label_is_used_only_when_its_probability_reaches_the_fixed_threshold(monkeypatch):
    fake_model(monkeypatch, lambda t: ("no_water", 0.9) if t == MISSED else ("low_pressure", 0.3))
    out, status = mc.classify_many([MISSED, "Dhanmondi 27 no water"])
    assert (out[0].kind, out[0].subtype, out[0].weight) == ("supply", "no_water", 1.0)      # model sure -> model wins
    assert out[0].matched == ["model:no_water p=0.90"]
    assert (out[1].kind, out[1].subtype) == ("supply", "no_water")                           # model unsure -> rules
    assert out[1].matched != ["model:low_pressure p=0.30"]
    assert status == {"classifier": "rules + MuRIL hybrid", "model_used": 1, "model_changed": 1}
    assert mc.HYBRID_MIN_PROB == 0.5


@pytest.mark.parametrize("label,kind,subtype", [("waterlogging", "unclear", "waterlogging"), ("other", "unclear", "no_keyword"),
                                                 ("vague", "supply", "vague"), ("low_pressure", "supply", "low_pressure")])
def test_every_model_label_maps_to_a_valid_classification(monkeypatch, label, kind, subtype):
    fake_model(monkeypatch, lambda t: (label, 0.99))
    c = mc.classify_many(["x"])[0][0]
    assert (c.kind, c.subtype) == (kind, subtype) and (c.weight > 0) == (kind == "supply")


def test_a_broken_model_never_breaks_role_3(monkeypatch):
    monkeypatch.setattr(mc, "enabled", lambda: True)
    def boom(texts, batch=32):
        raise RuntimeError("model file is corrupt")
    monkeypatch.setattr(mc, "predict_many", boom)
    out, status = mc.classify_many(["Dhanmondi 27 no water"])
    assert out[0].subtype == "no_water" and status["classifier"] == "rules (model failed)"


def test_empty_batch_is_fine(monkeypatch):
    fake_model(monkeypatch, lambda t: ("other", 1.0))
    assert mc.classify_many([])[0] == []


def _add(conn, rid, ts, text):
    conn.execute("INSERT INTO citizen_reports (report_id, ts, channel, text, language, landmark, dma_id_hint, lat, lon, duplicate_of, "
                 "source, ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (rid, ts, "app", text, "mixed", "", UTT, None, None, None, "test", "2025-12-01T00:00:00Z"))
    conn.commit()


def role3_for(conn):
    return {o["dma_id"]: o for o in role3.run(conn, as_of=AS_OF)}[UTT]


def test_role3_reports_which_classifier_it_used_and_is_unchanged_by_default(conn, monkeypatch):
    monkeypatch.delenv("COMPLAINT_MODEL", raising=False)
    _add(conn, "T1", "2025-12-01T17:50:00Z", MISSED)
    o = role3_for(conn)
    assert o["details"]["classifier"]["classifier"] == "rules"
    assert o["details"]["supply_reports"] == 0                                # the rules miss this wording


def test_role3_counts_a_report_the_model_is_sure_about(conn, monkeypatch):
    _add(conn, "T1", "2025-12-01T17:50:00Z", MISSED)
    fake_model(monkeypatch, lambda t: ("no_water", 0.92))
    o = role3_for(conn)
    assert o["details"]["classifier"] == {"classifier": "rules + MuRIL hybrid", "model_used": 1, "model_changed": 1}
    assert o["details"]["supply_reports"] == 1 and o["score"] > 0
