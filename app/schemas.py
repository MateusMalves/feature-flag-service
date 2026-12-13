import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.evaluation import OPERATORS

KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
Environment = Literal["dev", "staging", "prod"]


def _check_key(value: str) -> str:
    if not KEY_RE.match(value):
        raise ValueError("key must match ^[a-z][a-z0-9_-]{1,63}$")
    return value


class FlagCreate(BaseModel):
    key: str
    environment: Environment = "prod"
    description: str = Field(default="", max_length=500)
    enabled: bool = True
    rollout_percentage: float = Field(default=0.0, ge=0, le=100)

    _key = field_validator("key")(_check_key)


class FlagPatch(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None
    rollout_percentage: float | None = Field(default=None, ge=0, le=100)
    expected_version: int | None = Field(default=None, ge=1)


class RuleCreate(BaseModel):
    priority: int = Field(ge=0, le=10_000)
    attribute: str = Field(min_length=1, max_length=64)
    operator: str
    value: Any
    result: bool

    @model_validator(mode="after")
    def _check_operator_value(self):
        if self.operator not in OPERATORS:
            raise ValueError(f"operator must be one of {sorted(OPERATORS)}")
        if self.operator in {"in", "not_in"} and not isinstance(self.value, list):
            raise ValueError(f"{self.operator} requires a list value")
        if self.operator in {"gt", "gte", "lt", "lte"} and (
            not isinstance(self.value, int | float)
            or isinstance(self.value, bool)
        ):
            raise ValueError(f"{self.operator} requires a numeric value")
        return self


class OverridePut(BaseModel):
    subject_id: str = Field(min_length=1, max_length=128)
    value: bool


class EvaluateRequest(BaseModel):
    key: str
    environment: Environment = "prod"
    subject_id: str | None = Field(default=None, max_length=128)
    attributes: dict[str, Any] = Field(default_factory=dict)

    _key = field_validator("key")(_check_key)


class BatchEvaluateRequest(BaseModel):
    requests: list[EvaluateRequest] = Field(min_length=1, max_length=100)


class RuleOut(BaseModel):
    id: int
    priority: int
    attribute: str
    operator: str
    value: Any
    result: bool

    model_config = {"from_attributes": True}


class OverrideOut(BaseModel):
    id: int
    subject_id: str
    value: bool

    model_config = {"from_attributes": True}


class FlagOut(BaseModel):
    id: int
    key: str
    environment: str
    description: str
    enabled: bool
    rollout_percentage: float
    version: int
    archived_at: datetime | None
    evaluation_count: int
    last_evaluated_at: datetime | None
    created_at: datetime
    updated_at: datetime
    rules: list[RuleOut] = []
    overrides: list[OverrideOut] = []

    model_config = {"from_attributes": True}


class DecisionOut(BaseModel):
    key: str
    environment: str
    value: bool
    reason: str
    bucket: int | None = None
    matched_rule_id: int | None = None
    flag_version: int


class AuditOut(BaseModel):
    id: int
    action: str
    actor: str
    details: dict
    created_at: datetime

    model_config = {"from_attributes": True}
