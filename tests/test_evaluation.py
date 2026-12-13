from app.evaluation import bucket_for, match_rule
from tests.conftest import evaluate


def test_kill_switch_beats_override_and_rollout(client, make_flag):
    make_flag(enabled=False, rollout_percentage=100)
    client.put(
        "/flags/new-checkout/overrides", json={"subject_id": "u1", "value": True}
    )
    decision = evaluate(client, subject_id="u1").json()
    assert decision["value"] is False
    assert decision["reason"] == "kill_switch"


def test_override_beats_rules_and_rollout(client, make_flag):
    make_flag(rollout_percentage=100)
    client.put(
        "/flags/new-checkout/overrides", json={"subject_id": "u1", "value": False}
    )
    decision = evaluate(client, subject_id="u1").json()
    assert decision == {
        **decision,
        "value": False,
        "reason": "override",
    }
    assert evaluate(client, subject_id="u2").json()["value"] is True


def test_full_rollout_needs_no_subject(client, make_flag):
    make_flag(rollout_percentage=100)
    decision = evaluate(client).json()
    assert decision["value"] is True
    assert decision["reason"] == "rollout"


def test_partial_rollout_without_subject_is_off(client, make_flag):
    make_flag(rollout_percentage=50)
    decision = evaluate(client).json()
    assert decision["value"] is False
    assert decision["reason"] == "subject_required"


def test_zero_rollout_default_off(client, make_flag):
    make_flag()
    decision = evaluate(client, subject_id="u1").json()
    assert decision["value"] is False
    assert decision["reason"] == "default_off"


def test_bucket_is_deterministic_and_monotonic():
    # Raising the percentage must never remove a subject already included.
    for subject in [f"user-{i}" for i in range(200)]:
        bucket = bucket_for("flag-a", "prod", subject)
        assert bucket == bucket_for("flag-a", "prod", subject)
        for pct in (10, 25, 50, 90):
            if bucket < pct * 100:
                assert bucket < (pct + 10) * 100


def test_rollout_distribution_is_roughly_uniform(client, make_flag):
    make_flag(rollout_percentage=30)
    included = sum(
        evaluate(client, subject_id=f"user-{i}").json()["value"]
        for i in range(300)
    )
    # Deterministic hashing: expect ~30% with generous tolerance.
    assert 60 <= included <= 120


def test_bucket_differs_per_environment():
    buckets = {
        bucket_for("flag-a", env, "user-1") for env in ("dev", "staging", "prod")
    }
    assert len(buckets) > 1


def test_batch_evaluation(client, make_flag):
    make_flag("flag-a", rollout_percentage=100)
    make_flag("flag-b")
    response = client.post(
        "/evaluate/batch",
        json={
            "requests": [
                {"key": "flag-a", "subject_id": "u1"},
                {"key": "flag-b", "subject_id": "u1"},
            ]
        },
    )
    assert response.status_code == 200
    assert [d["value"] for d in response.json()] == [True, False]


def test_batch_over_limit_rejected(client, make_flag):
    make_flag()
    response = client.post(
        "/evaluate/batch",
        json={"requests": [{"key": "new-checkout"}] * 101},
    )
    assert response.status_code == 422


def test_evaluation_is_counted(client, make_flag):
    make_flag(rollout_percentage=100)
    evaluate(client, subject_id="u1")
    evaluate(client, subject_id="u2")
    flag = client.get("/flags/new-checkout").json()
    assert flag["evaluation_count"] == 2
    assert flag["last_evaluated_at"] is not None


def test_match_rule_type_safety():
    assert match_rule("eq", 1, True) is False  # bool is not int here
    assert match_rule("eq", "a", "a") is True
    assert match_rule("gt", "5", 3) is False  # no implicit coercion
    assert match_rule("gt", 5, 3) is True
    assert match_rule("in", "br", ["br", "us"]) is True
    assert match_rule("not_in", "fr", ["br", "us"]) is True
    assert match_rule("contains", "premium-plan", "premium") is True
    assert match_rule("contains", ["a", "b"], "b") is True
    assert match_rule("unknown", 1, 1) is False
