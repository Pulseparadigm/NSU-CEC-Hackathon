"""State that several worker processes must agree on (functional checks, not load tests)."""
from app.api.resilience import ResilienceState
from app.db import bump_data_version, connect, data_version, get_state, reset_all, set_state
from app.ingest.db import ensure_schema


def _db(tmp_path):
    conn = connect(tmp_path / "w.db")
    ensure_schema(conn)
    return conn


def test_resilience_switches_are_shared_between_two_workers(tmp_path):
    _db(tmp_path).close()
    a, b = ResilienceState(), ResilienceState()
    a.bind(tmp_path / "w.db")
    b.bind(tmp_path / "w.db")
    a.update(fusion_down=True, disabled_roles=["reports"])
    b._read_at = 0.0  # let the TTL expire instead of sleeping
    assert b.fusion_down is True and b.disabled_roles == {"reports"} and b.db_readonly is False


def test_unbound_state_is_plain_memory():
    s = ResilienceState()
    s.update(db_readonly=True)
    assert s.db_readonly is True


def test_reset_keeps_version_counting_up_and_keeps_switches(tmp_path):
    conn = _db(tmp_path)
    bump_data_version(conn)
    set_state(conn, "res.fusion_down", "1")
    conn.commit()
    before = data_version(conn)
    reset_all(conn)
    assert data_version(conn) > before          # other workers' caches must not look valid after a reset
    assert get_state(conn, "res.fusion_down") == "1"
