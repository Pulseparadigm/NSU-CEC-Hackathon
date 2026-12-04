import json
import logging

from app.api.observability import JsonFormatter, redact


def test_redact_phone_email_tokens_but_not_timestamps():
    s = "call 01712345678 or +8801812345678, mail a.b@example.com token=abc123 at 2025-12-01T16:05:00Z WO-8831"
    out = redact(s)
    assert "01712345678" not in out and "8801812345678" not in out and "example.com" not in out
    assert "abc123" not in out
    assert "2025-12-01T16:05:00Z" in out and "WO-8831" in out


def test_redact_sensitive_keys():
    out = redact({"report_id": "RPT-1", "text": "my number 01712345678", "lat": 23.75, "nested": {"email": "x@y.z"}})
    assert out["report_id"] == "RPT-1" and out["text"] == "[redacted]" and out["lat"] == "[redacted]"
    assert out["nested"]["email"] == "[redacted]"


def test_json_formatter_emits_valid_json():
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "hello 01712345678", (), None)
    rec.event = "x"
    d = json.loads(JsonFormatter().format(rec))
    assert d["event"] == "x" and "[phone]" in d["msg"] and d["level"] == "INFO"
