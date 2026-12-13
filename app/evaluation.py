"""Pure evaluation logic, kept free of DB/HTTP so it is unit-testable.

Decision order (first hit wins):
1. archived flag            -> False, reason "archived"
2. kill switch (enabled=F)  -> False, reason "kill_switch"
3. subject override         -> override value, reason "override"
4. first matching rule      -> rule result, reason "rule"
5. percentage rollout       -> deterministic bucket, reason "rollout"
6. otherwise                -> False, reason "default_off"
"""

import hashlib
from dataclasses import dataclass
from typing import Any

OPERATORS = {"eq", "neq", "in", "not_in", "gt", "gte", "lt", "lte", "contains"}


@dataclass
class Decision:
    value: bool
    reason: str
    bucket: int | None = None
    matched_rule_id: int | None = None


def bucket_for(flag_key: str, environment: str, subject_id: str) -> int:
    """Stable bucket in [0, 10000). Same subject always lands in the same
    bucket for a flag, so raising the rollout never kicks anyone out."""
    digest = hashlib.sha256(
        f"{flag_key}:{environment}:{subject_id}".encode()
    ).hexdigest()
    return int(digest[:8], 16) % 10_000


def _comparable(a: Any, b: Any) -> bool:
    # bool is a subclass of int in Python; True == 1 must not match a rule.
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)
    return isinstance(a, int | float) and isinstance(b, int | float) or (
        isinstance(a, str) and isinstance(b, str)
    )


def match_rule(operator: str, actual: Any, expected: Any) -> bool:
    """Type mismatches never match instead of raising: a bad attribute type
    from a caller must not take flag evaluation down."""
    if operator == "eq":
        return _comparable(actual, expected) and actual == expected
    if operator == "neq":
        return _comparable(actual, expected) and actual != expected
    if operator == "in":
        return isinstance(expected, list) and any(
            _comparable(actual, item) and actual == item for item in expected
        )
    if operator == "not_in":
        return isinstance(expected, list) and all(
            not (_comparable(actual, item) and actual == item) for item in expected
        )
    if operator in {"gt", "gte", "lt", "lte"}:
        if not (
            isinstance(actual, int | float)
            and not isinstance(actual, bool)
            and isinstance(expected, int | float)
            and not isinstance(expected, bool)
        ):
            return False
        return {
            "gt": actual > expected,
            "gte": actual >= expected,
            "lt": actual < expected,
            "lte": actual <= expected,
        }[operator]
    if operator == "contains":
        if isinstance(actual, str) and isinstance(expected, str):
            return expected in actual
        if isinstance(actual, list):
            return any(
                _comparable(item, expected) and item == expected for item in actual
            )
        return False
    return False


def evaluate(flag, rules, overrides, subject_id, attributes) -> Decision:
    if flag.archived_at is not None:
        return Decision(False, "archived")
    if not flag.enabled:
        return Decision(False, "kill_switch")
    if subject_id is not None:
        for override in overrides:
            if override.subject_id == subject_id:
                return Decision(override.value, "override")
    attributes = attributes or {}
    for rule in sorted(rules, key=lambda r: (r.priority, r.id)):
        if rule.attribute in attributes and match_rule(
            rule.operator, attributes[rule.attribute], rule.value
        ):
            return Decision(rule.result, "rule", matched_rule_id=rule.id)
    if flag.rollout_percentage >= 100:
        return Decision(True, "rollout", bucket=0)
    if flag.rollout_percentage > 0:
        if subject_id is None:
            return Decision(False, "subject_required")
        bucket = bucket_for(flag.key, flag.environment, subject_id)
        return Decision(bucket < flag.rollout_percentage * 100, "rollout", bucket)
    return Decision(False, "default_off")
