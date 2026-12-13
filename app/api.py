import hmac
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.db import get_db
from app.evaluation import evaluate
from app.models import AuditLog, Flag, Override, Rule, utcnow
from app.schemas import (
    AuditOut,
    BatchEvaluateRequest,
    DecisionOut,
    EvaluateRequest,
    FlagCreate,
    FlagOut,
    FlagPatch,
    OverrideOut,
    OverridePut,
    RuleCreate,
    RuleOut,
)

router = APIRouter()


def require_admin(x_api_key: str | None = Header(default=None)):
    if settings.admin_api_key and not hmac.compare_digest(
        x_api_key or "", settings.admin_api_key
    ):
        raise HTTPException(401, "invalid or missing X-API-Key")


def actor(x_actor: str = Header(default="api")) -> str:
    return x_actor[:128]


def _audit(db, flag, action, who, details=None):
    db.add(
        AuditLog(
            flag_id=flag.id,
            flag_key=flag.key,
            environment=flag.environment,
            action=action,
            actor=who,
            details=details or {},
        )
    )


def _get_flag(db: Session, key: str, environment: str) -> Flag:
    flag = db.scalar(
        select(Flag)
        .where(Flag.key == key, Flag.environment == environment)
        .options(selectinload(Flag.rules), selectinload(Flag.overrides))
    )
    if flag is None:
        raise HTTPException(404, f"flag {key!r} not found in {environment}")
    return flag


def _touch(flag: Flag):
    flag.version += 1
    flag.updated_at = utcnow()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.post(
    "/flags", status_code=201, response_model=FlagOut,
    dependencies=[Depends(require_admin)],
)
def create_flag(body: FlagCreate, db: Session = Depends(get_db), who=Depends(actor)):
    flag = Flag(**body.model_dump())
    db.add(flag)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, f"flag {body.key!r} already exists in {body.environment}"
        ) from None
    _audit(db, flag, "flag.created", who, body.model_dump())
    db.commit()
    db.refresh(flag)
    return flag


@router.get("/flags", response_model=list[FlagOut])
def list_flags(
    environment: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Flag).options(selectinload(Flag.rules), selectinload(Flag.overrides))
    if environment:
        stmt = stmt.where(Flag.environment == environment)
    if search:
        stmt = stmt.where(Flag.key.ilike(f"%{search}%"))
    if not include_archived:
        stmt = stmt.where(Flag.archived_at.is_(None))
    return db.scalars(
        stmt.order_by(Flag.key, Flag.environment).limit(limit).offset(offset)
    ).all()


@router.get("/flags/stale", response_model=list[FlagOut])
def stale_flags(
    days: int = Query(default=30, ge=1, le=3650), db: Session = Depends(get_db)
):
    """Flags nobody evaluated recently: candidates for cleanup. A flag that
    was never evaluated counts as stale only once it is older than `days`."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    stmt = (
        select(Flag)
        .where(Flag.archived_at.is_(None))
        .where(
            (Flag.last_evaluated_at.is_not(None) & (Flag.last_evaluated_at < cutoff))
            | (Flag.last_evaluated_at.is_(None) & (Flag.created_at < cutoff))
        )
        .options(selectinload(Flag.rules), selectinload(Flag.overrides))
        .order_by(Flag.key)
    )
    return db.scalars(stmt).all()


@router.get("/flags/{key}", response_model=FlagOut)
def get_flag(key: str, environment: str = "prod", db: Session = Depends(get_db)):
    return _get_flag(db, key, environment)


@router.patch(
    "/flags/{key}", response_model=FlagOut, dependencies=[Depends(require_admin)]
)
def patch_flag(
    key: str,
    body: FlagPatch,
    environment: str = "prod",
    db: Session = Depends(get_db),
    who=Depends(actor),
):
    flag = _get_flag(db, key, environment)
    if flag.archived_at is not None:
        raise HTTPException(409, "flag is archived; unarchive it first")
    if body.expected_version is not None and body.expected_version != flag.version:
        raise HTTPException(
            409,
            f"version conflict: expected {body.expected_version}, "
            f"current {flag.version}",
        )
    changes = body.model_dump(exclude_unset=True, exclude={"expected_version"})
    for field, value in changes.items():
        setattr(flag, field, value)
    _touch(flag)
    _audit(db, flag, "flag.updated", who, changes)
    db.commit()
    db.refresh(flag)
    return flag


@router.delete(
    "/flags/{key}", response_model=FlagOut, dependencies=[Depends(require_admin)]
)
def archive_flag(
    key: str, environment: str = "prod", db: Session = Depends(get_db),
    who=Depends(actor),
):
    """Soft delete: archived flags evaluate to False and keep their history."""
    flag = _get_flag(db, key, environment)
    if flag.archived_at is None:
        flag.archived_at = utcnow()
        _touch(flag)
        _audit(db, flag, "flag.archived", who)
        db.commit()
        db.refresh(flag)
    return flag


@router.post(
    "/flags/{key}/unarchive", response_model=FlagOut,
    dependencies=[Depends(require_admin)],
)
def unarchive_flag(
    key: str, environment: str = "prod", db: Session = Depends(get_db),
    who=Depends(actor),
):
    flag = _get_flag(db, key, environment)
    if flag.archived_at is not None:
        flag.archived_at = None
        _touch(flag)
        _audit(db, flag, "flag.unarchived", who)
        db.commit()
        db.refresh(flag)
    return flag


@router.post(
    "/flags/{key}/rules", status_code=201, response_model=RuleOut,
    dependencies=[Depends(require_admin)],
)
def add_rule(
    key: str, body: RuleCreate, environment: str = "prod",
    db: Session = Depends(get_db), who=Depends(actor),
):
    flag = _get_flag(db, key, environment)
    rule = Rule(flag_id=flag.id, **body.model_dump())
    db.add(rule)
    _touch(flag)
    db.flush()
    _audit(db, flag, "rule.added", who, {**body.model_dump(), "rule_id": rule.id})
    db.commit()
    db.refresh(rule)
    return rule


@router.delete(
    "/flags/{key}/rules/{rule_id}", status_code=204,
    dependencies=[Depends(require_admin)],
)
def delete_rule(
    key: str, rule_id: int, environment: str = "prod",
    db: Session = Depends(get_db), who=Depends(actor),
):
    flag = _get_flag(db, key, environment)
    rule = db.get(Rule, rule_id)
    if rule is None or rule.flag_id != flag.id:
        raise HTTPException(404, "rule not found for this flag")
    db.delete(rule)
    _touch(flag)
    _audit(db, flag, "rule.deleted", who, {"rule_id": rule_id})
    db.commit()


@router.put(
    "/flags/{key}/overrides", response_model=OverrideOut,
    dependencies=[Depends(require_admin)],
)
def put_override(
    key: str, body: OverridePut, environment: str = "prod",
    db: Session = Depends(get_db), who=Depends(actor),
):
    flag = _get_flag(db, key, environment)
    override = db.scalar(
        select(Override).where(
            Override.flag_id == flag.id, Override.subject_id == body.subject_id
        )
    )
    if override is None:
        override = Override(flag_id=flag.id, **body.model_dump())
        db.add(override)
    else:
        override.value = body.value
    _touch(flag)
    db.flush()
    _audit(db, flag, "override.set", who, body.model_dump())
    db.commit()
    db.refresh(override)
    return override


@router.delete(
    "/flags/{key}/overrides/{subject_id}", status_code=204,
    dependencies=[Depends(require_admin)],
)
def delete_override(
    key: str, subject_id: str, environment: str = "prod",
    db: Session = Depends(get_db), who=Depends(actor),
):
    flag = _get_flag(db, key, environment)
    override = db.scalar(
        select(Override).where(
            Override.flag_id == flag.id, Override.subject_id == subject_id
        )
    )
    if override is None:
        raise HTTPException(404, "override not found")
    db.delete(override)
    _touch(flag)
    _audit(db, flag, "override.deleted", who, {"subject_id": subject_id})
    db.commit()


@router.get("/flags/{key}/audit", response_model=list[AuditOut])
def flag_audit(
    key: str, environment: str = "prod",
    limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db),
):
    flag = _get_flag(db, key, environment)
    return db.scalars(
        select(AuditLog)
        .where(AuditLog.flag_id == flag.id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    ).all()


def _evaluate_one(db: Session, body: EvaluateRequest) -> DecisionOut:
    flag = _get_flag(db, body.key, body.environment)
    decision = evaluate(
        flag, flag.rules, flag.overrides, body.subject_id, body.attributes
    )
    flag.evaluation_count += 1
    flag.last_evaluated_at = utcnow()
    return DecisionOut(
        key=flag.key,
        environment=flag.environment,
        value=decision.value,
        reason=decision.reason,
        bucket=decision.bucket,
        matched_rule_id=decision.matched_rule_id,
        flag_version=flag.version,
    )


@router.post("/evaluate", response_model=DecisionOut)
def evaluate_flag(body: EvaluateRequest, db: Session = Depends(get_db)):
    result = _evaluate_one(db, body)
    db.commit()
    return result


@router.post("/evaluate/batch", response_model=list[DecisionOut])
def evaluate_batch(body: BatchEvaluateRequest, db: Session = Depends(get_db)):
    results = [_evaluate_one(db, request) for request in body.requests]
    db.commit()
    return results
