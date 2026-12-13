from tests.conftest import evaluate


def _add_rule(client, **overrides):
    body = {
        "priority": 10,
        "attribute": "plan",
        "operator": "eq",
        "value": "premium",
        "result": True,
    }
    body.update(overrides)
    return client.post("/flags/new-checkout/rules", json=body)


def test_rule_match_and_miss(client, make_flag):
    make_flag()
    assert _add_rule(client).status_code == 201
    hit = evaluate(client, subject_id="u1", attributes={"plan": "premium"}).json()
    assert hit["value"] is True
    assert hit["reason"] == "rule"
    assert hit["matched_rule_id"] is not None
    miss = evaluate(client, subject_id="u1", attributes={"plan": "free"}).json()
    assert miss["value"] is False
    assert miss["reason"] == "default_off"
    # Missing attribute never matches and never errors.
    assert evaluate(client, subject_id="u1").json()["value"] is False


def test_lowest_priority_rule_wins(client, make_flag):
    make_flag(rollout_percentage=100)
    _add_rule(client, priority=20, result=True)
    _add_rule(client, priority=5, result=False)
    decision = evaluate(
        client, subject_id="u1", attributes={"plan": "premium"}
    ).json()
    assert decision["value"] is False


def test_rule_validation(client, make_flag):
    make_flag()
    assert _add_rule(client, operator="regex").status_code == 422
    assert _add_rule(client, operator="in", value="premium").status_code == 422
    assert _add_rule(client, operator="gt", value="3").status_code == 422
    assert _add_rule(
        client, operator="in", value=["premium", "enterprise"]
    ).status_code == 201


def test_delete_rule(client, make_flag):
    make_flag()
    rule = _add_rule(client).json()
    assert client.delete(
        f"/flags/new-checkout/rules/{rule['id']}"
    ).status_code == 204
    decision = evaluate(
        client, subject_id="u1", attributes={"plan": "premium"}
    ).json()
    assert decision["value"] is False
    assert client.delete(
        f"/flags/new-checkout/rules/{rule['id']}"
    ).status_code == 404


def test_rule_of_another_flag_cannot_be_deleted_via_wrong_key(client, make_flag):
    make_flag()
    make_flag("other-flag")
    rule = _add_rule(client).json()
    assert client.delete(
        f"/flags/other-flag/rules/{rule['id']}"
    ).status_code == 404


def test_override_upsert_and_delete(client, make_flag):
    make_flag()
    client.put(
        "/flags/new-checkout/overrides", json={"subject_id": "u1", "value": True}
    )
    assert evaluate(client, subject_id="u1").json()["value"] is True
    client.put(
        "/flags/new-checkout/overrides", json={"subject_id": "u1", "value": False}
    )
    assert evaluate(client, subject_id="u1").json()["value"] is False
    flag = client.get("/flags/new-checkout").json()
    assert len(flag["overrides"]) == 1  # upsert, not duplicate
    assert client.delete("/flags/new-checkout/overrides/u1").status_code == 204
    assert client.delete("/flags/new-checkout/overrides/u1").status_code == 404


def test_mutations_bump_flag_version(client, make_flag):
    flag = make_flag()
    _add_rule(client)
    after_rule = client.get("/flags/new-checkout").json()
    assert after_rule["version"] == flag["version"] + 1
    client.put(
        "/flags/new-checkout/overrides", json={"subject_id": "u1", "value": True}
    )
    after_override = client.get("/flags/new-checkout").json()
    assert after_override["version"] == after_rule["version"] + 1
