"""SQLAlchemy 2.0 ORM models for execution history, rule results, and schema snapshots."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative base for DataGuard metadata tables."""


class MigrationVersionORM(Base):
    """Tracks applied database schema migrations."""

    __tablename__ = "dg_schema_migrations"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class ExecutionORM(Base):
    """Stores top-level validation/reconciliation execution metadata."""

    __tablename__ = "dg_executions"
    __table_args__ = (
        Index("ix_dg_executions_dataset_started", "dataset_name", "started_at"),
        Index("ix_dg_executions_status", "status"),
    )

    execution_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dataset_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    quality_gate_passed: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_rules: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_rules: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_rules: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)

    rule_results: Mapped[list[RuleResultORM]] = relationship(
        back_populates="execution",
        cascade="all, delete-orphan",
    )


class RuleResultORM(Base):
    """Stores normalized rule-level validation results separately for fast querying."""

    __tablename__ = "dg_rule_results"
    __table_args__ = (
        Index("ix_dg_rule_results_exec_rule", "execution_id", "rule_id"),
        Index("ix_dg_rule_results_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("dg_executions.execution_id", ondelete="CASCADE"),
        nullable=False,
    )
    rule_id: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_name: Mapped[str] = mapped_column(String(255), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(64), nullable=False)
    column_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    dimension: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    total_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)

    execution: Mapped[ExecutionORM] = relationship(back_populates="rule_results")


class SchemaSnapshotORM(Base):
    """Stores historical dataset schema snapshots for drift tracking."""

    __tablename__ = "dg_schema_snapshots"
    __table_args__ = (
        Index("ix_dg_schema_dataset_captured", "dataset_name", "captured_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
