from datetime import UTC, datetime, timedelta

from app import api
from app.config import Settings
from app.models import Flag
from tests.conftest import evaluate


def test_audit_trail_records_mutations_with_actor(client, make_flag):
    make_flag()
    client.patch(
        "/flags/new-checkout",
        json={"rollout_percentage": 10},
        headers={"X-Actor": "mateus"},
    )
    client.put(
        "/flags/new-checkout/overrides", json={"subject_id": "u1", "value": True}
    )
    audit = client.get("/flags/new-checkout/audit").json()
    actions = [entry["action"] for entry in audit]
    assert actions == ["override.set", "flag.updated", "flag.created"]
    assert audit[1]["actor"] == "mateus"
    assert audit[1]["details"] == {"rollout_percentage": 10.0}


def test_stale_flags(client, make_flag):
    make_flag("fresh-flag", rollout_percentage=100)
    make_flag("old-unevaluated")
    make_flag("old-evaluated", rollout_percentage=100)
    evaluate(client, key="fresh-flag", subject_id="u1")
    evaluate(client, key="old-evaluated", subject_id="u1")
    long_ago = datetime.now(UTC) - timedelta(days=90)
    with client.session_factory() as db:
        for flag in db.query(Flag).all():
            if flag.key == "old-unevaluated":
                flag.created_at = long_ago
            if flag.key == "old-evaluated":
                flag.last_evaluated_at = long_ago
        db.commit()
    stale = client.get("/flags/stale?days=30").json()
    assert sorted(f["key"] for f in stale) == ["old-evaluated", "old-unevaluated"]


def test_admin_api_key_protects_writes_not_reads(client, make_flag, monkeypatch):
    monkeypatch.setattr(
        api, "settings", Settings(admin_api_key="test-secret")
    )
    assert client.post("/flags", json={"key": "guarded"}).status_code == 401
    assert client.post(
        "/flags", json={"key": "guarded"}, headers={"X-API-Key": "wrong"}
    ).status_code == 401
    created = client.post(
        "/flags",
        json={"key": "guarded", "rollout_percentage": 100},
        headers={"X-API-Key": "test-secret"},
    )
    assert created.status_code == 201
    # Reads and evaluation stay open: SDKs evaluate without the admin key.
    assert client.get("/flags/guarded").status_code == 200
    assert evaluate(client, key="guarded", subject_id="u1").status_code == 200
