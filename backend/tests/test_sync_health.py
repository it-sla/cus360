from datetime import datetime, timedelta, timezone

from app.main import sync_health

NOW = datetime(2026, 1, 10, tzinfo=timezone.utc)
FRESH = NOW - timedelta(minutes=1)


def health(enabled=True, beat=FRESH, success=FRESH, status="completed"):
    return sync_health(enabled, beat, success, status, NOW, 26)


def test_ok_and_off():
    assert health() == {"state": "ok", "problems": []}
    assert health(enabled=False, beat=None)["state"] == "off"


def test_each_failure_is_degraded():
    for case in (
        health(beat=None),
        health(beat=NOW - timedelta(hours=1)),
        health(success=NOW - timedelta(hours=27)),
        health(success=None),
        health(status="completed_with_errors"),
        health(status="failed"),
    ):
        assert case["state"] == "degraded" and len(case["problems"]) == 1
