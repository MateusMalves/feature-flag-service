from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Flag(Base):
    __tablename__ = "flags"
    __table_args__ = (UniqueConstraint("key", "environment", name="uq_flag_key_env"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    environment: Mapped[str] = mapped_column(String(32), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    # Kill switch: when False, evaluation is always False (overrides included).
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    rollout_percentage: Mapped[float] = mapped_column(Float, default=0.0)
    # Optimistic-locking counter, bumped on every mutation of the flag,
    # its rules or its overrides.
    version: Mapped[int] = mapped_column(Integer, default=1)
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    evaluation_count: Mapped[int] = mapped_column(Integer, default=0)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    rules: Mapped[list["Rule"]] = relationship(
        back_populates="flag", cascade="all, delete-orphan", order_by="Rule.priority"
    )
    overrides: Mapped[list["Override"]] = relationship(
        back_populates="flag", cascade="all, delete-orphan"
    )


class Rule(Base):
    """Targeting rule: first matching rule (lowest priority) decides."""

    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    flag_id: Mapped[int] = mapped_column(ForeignKey("flags.id"), index=True)
    priority: Mapped[int] = mapped_column(Integer)
    attribute: Mapped[str] = mapped_column(String(64))
    operator: Mapped[str] = mapped_column(String(16))
    value: Mapped[object] = mapped_column(JSON)
    result: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    flag: Mapped[Flag] = relationship(back_populates="rules")


class Override(Base):
    """Per-subject forced value (e.g. internal testers, support cases)."""

    __tablename__ = "overrides"
    __table_args__ = (
        UniqueConstraint("flag_id", "subject_id", name="uq_override_subject"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    flag_id: Mapped[int] = mapped_column(ForeignKey("flags.id"), index=True)
    subject_id: Mapped[str] = mapped_column(String(128))
    value: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    flag: Mapped[Flag] = relationship(back_populates="overrides")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    flag_id: Mapped[int | None] = mapped_column(
        ForeignKey("flags.id"), nullable=True, index=True
    )
    flag_key: Mapped[str] = mapped_column(String(64), index=True)
    environment: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str] = mapped_column(String(128), default="api")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
