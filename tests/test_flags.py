from tests.conftest import evaluate


def test_create_and_get_flag(client, make_flag):
    flag = make_flag(description="New checkout flow")
    assert flag["version"] == 1
    response = client.get("/flags/new-checkout")
    assert response.status_code == 200
    assert response.json()["description"] == "New checkout flow"


def test_duplicate_key_same_environment_conflicts(client, make_flag):
    make_flag()
    response = client.post("/flags", json={"key": "new-checkout"})
    assert response.status_code == 409


def test_same_key_in_another_environment_is_a_different_flag(client, make_flag):
    make_flag()
    response = client.post(
        "/flags", json={"key": "new-checkout", "environment": "staging"}
    )
    assert response.status_code == 201


def test_invalid_key_rejected(client):
    for key in ["NewCheckout", "1abc", "a", "has space", ""]:
        assert client.post("/flags", json={"key": key}).status_code == 422, key


def test_rollout_percentage_bounds(client):
    assert client.post(
        "/flags", json={"key": "ok-flag", "rollout_percentage": 101}
    ).status_code == 422
    assert client.post(
        "/flags", json={"key": "ok-flag", "rollout_percentage": -1}
    ).status_code == 422


def test_get_missing_flag_404(client):
    assert client.get("/flags/nope").status_code == 404
    assert evaluate(client, key="nope").status_code == 404


def test_patch_with_optimistic_locking(client, make_flag):
    flag = make_flag()
    ok = client.patch(
        "/flags/new-checkout",
        json={"rollout_percentage": 25, "expected_version": flag["version"]},
    )
    assert ok.status_code == 200
    assert ok.json()["version"] == flag["version"] + 1
    stale = client.patch(
        "/flags/new-checkout",
        json={"rollout_percentage": 50, "expected_version": flag["version"]},
    )
    assert stale.status_code == 409


def test_archive_blocks_patch_and_evaluates_false(client, make_flag):
    make_flag(rollout_percentage=100)
    assert evaluate(client, subject_id="u1").json()["value"] is True
    archived = client.delete("/flags/new-checkout")
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None
    decision = evaluate(client, subject_id="u1").json()
    assert decision["value"] is False
    assert decision["reason"] == "archived"
    assert client.patch(
        "/flags/new-checkout", json={"rollout_percentage": 10}
    ).status_code == 409
    # Archived flags disappear from the default list but stay auditable.
    assert client.get("/flags").json() == []
    assert len(client.get("/flags?include_archived=true").json()) == 1


def test_unarchive_restores_evaluation(client, make_flag):
    make_flag(rollout_percentage=100)
    client.delete("/flags/new-checkout")
    client.post("/flags/new-checkout/unarchive")
    assert evaluate(client, subject_id="u1").json()["value"] is True


def test_list_filters(client, make_flag):
    make_flag("alpha-flag")
    make_flag("beta-flag", environment="staging")
    assert [f["key"] for f in client.get("/flags").json()] == [
        "alpha-flag",
        "beta-flag",
    ]
    staging = client.get("/flags?environment=staging").json()
    assert [f["key"] for f in staging] == ["beta-flag"]
    assert [f["key"] for f in client.get("/flags?search=alph").json()] == [
        "alpha-flag"
    ]


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
