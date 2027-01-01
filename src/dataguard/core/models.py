"""Core domain models for DataGuard using Pydantic v2."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_execution_id() -> str:
    """Generate a unique execution identifier."""
    return f"exec_{uuid4().hex[:12]}"


class RuleType(StrEnum):
    """Supported native validation rule types."""

    NOT_NULL = "NOT_NULL"
    UNIQUE = "UNIQUE"
    NOT_EMPTY = "NOT_EMPTY"
    MIN_VALUE = "MIN_VALUE"
    MAX_VALUE = "MAX_VALUE"
    VALUE_RANGE = "VALUE_RANGE"
    REGEX = "REGEX"
    ACCEPTED_VALUES = "ACCEPTED_VALUES"
    DATA_TYPE = "DATA_TYPE"
    REFERENTIAL_INTEGRITY = "REFERENTIAL_INTEGRITY"
    CUSTOM_PYTHON_RULE = "CUSTOM_PYTHON_RULE"
    ROW_COUNT = "ROW_COUNT"


class Severity(StrEnum):
    """Configurable rule severity levels."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class RuleStatus(StrEnum):
    """Outcome of evaluating an individual validation rule."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


class ExecutionStatus(StrEnum):
    """Overall status of a DataGuard execution."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    WARN = "WARN"
    ERROR = "ERROR"


class SchemaPolicyAction(StrEnum):
    """Action taken when a schema drift event is detected."""

    FAIL = "FAIL"
    WARN = "WARN"
    IGNORE = "IGNORE"


class QualityDimension(StrEnum):
    """Data quality scoring dimensions."""

    COMPLETENESS = "completeness"
    UNIQUENESS = "uniqueness"
    VALIDITY = "validity"
    CONSISTENCY = "consistency"
    ACCURACY = "accuracy"
    TIMELINESS = "timeliness"


class FailedRowReference(BaseModel):
    """Pointer to a record that failed validation without leaking sensitive raw data."""

    model_config = ConfigDict(extra="forbid")

    row_index: int | None = None
    primary_key: dict[str, Any] = Field(default_factory=dict)
    column: str | None = None
    observed_value: Any = None
    reason: str = ""


class RuleResult(BaseModel):
    """Detailed result of evaluating a single validation rule."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    rule_name: str
    rule_type: RuleType
    description: str = ""
    column: str | None = None
    severity: Severity = Severity.HIGH
    dimension: QualityDimension = QualityDimension.VALIDITY
    status: RuleStatus
    total_records: int = 0
    passed_records: int = 0
    failed_records: int = 0
    failure_percentage: float = 0.0
    failed_row_references: list[FailedRowReference] = Field(default_factory=list)
    error_details: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    duration_ms: float = 0.0


class ColumnSchema(BaseModel):
    """Normalized representation of a single dataset column's schema."""

    model_config = ConfigDict(extra="forbid")

    name: str
    data_type: str
    raw_type: str
    nullable: bool = True
    position: int = 0


class SchemaSnapshot(BaseModel):
    """Point-in-time capture of a dataset's column schema."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    captured_at: datetime = Field(default_factory=utc_now)
    columns: list[ColumnSchema] = Field(default_factory=list)
    row_count: int | None = None

    def column_map(self) -> dict[str, ColumnSchema]:
        return {col.name: col for col in self.columns}


class SchemaChange(BaseModel):
    """A single detected difference between baseline and current schema."""

    model_config = ConfigDict(extra="forbid")

    change_type: str  # NEW_COLUMN, REMOVED_COLUMN, TYPE_CHANGE, NULLABLE_CHANGE, ORDER_CHANGE, POSSIBLE_RENAME
    column: str
    previous_value: Any = None
    current_value: Any = None
    action: SchemaPolicyAction = SchemaPolicyAction.WARN
    inferred: bool = False
    message: str = ""


class SchemaDiff(BaseModel):
    """Summary of schema drift between expected/baseline and observed schemas."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    has_drift: bool = False
    status: ExecutionStatus = ExecutionStatus.PASSED
    changes: list[SchemaChange] = Field(default_factory=list)
    baseline_captured_at: datetime | None = None
    current_captured_at: datetime = Field(default_factory=utc_now)


class ColumnMismatch(BaseModel):
    """Field-level discrepancy for a matched primary key."""

    model_config = ConfigDict(extra="forbid")

    primary_key: dict[str, Any]
    column: str
    source_value: Any = None
    target_value: Any = None
    difference_type: str = "VALUE_MISMATCH"  # VALUE_MISMATCH, NULL_MISMATCH, TOLERANCE_EXCEEDED


class AggregateComparison(BaseModel):
    """Aggregate metric comparison between source and target for a numeric column."""

    model_config = ConfigDict(extra="forbid")

    column: str
    metric: str  # sum, min, max, mean, non_null_count
    source_value: float | None = None
    target_value: float | None = None
    difference: float | None = None
    within_tolerance: bool = True


class ReconciliationResult(BaseModel):
    """Complete source-to-target reconciliation report."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    primary_key: list[str]
    source_row_count: int
    target_row_count: int
    matched_key_count: int = 0
    exact_match_count: int = 0
    missing_in_target_count: int = 0
    extra_in_target_count: int = 0
    source_duplicate_key_count: int = 0
    target_duplicate_key_count: int = 0
    source_null_key_count: int = 0
    target_null_key_count: int = 0
    mismatched_row_count: int = 0
    missing_in_target_keys: list[dict[str, Any]] = Field(default_factory=list)
    extra_in_target_keys: list[dict[str, Any]] = Field(default_factory=list)
    source_duplicate_keys: list[dict[str, Any]] = Field(default_factory=list)
    target_duplicate_keys: list[dict[str, Any]] = Field(default_factory=list)
    column_mismatches: list[ColumnMismatch] = Field(default_factory=list)
    aggregate_comparisons: list[AggregateComparison] = Field(default_factory=list)
    compared_columns: list[str] = Field(default_factory=list)
    source_only_columns: list[str] = Field(default_factory=list)
    target_only_columns: list[str] = Field(default_factory=list)
    hash_match: bool | None = None
    is_reconciled: bool = False
    duration_ms: float = 0.0


class ColumnProfile(BaseModel):
    """Statistical profile of a single column."""

    model_config = ConfigDict(extra="forbid")

    name: str
    data_type: str
    raw_type: str
    row_count: int
    null_count: int
    null_percentage: float
    distinct_count: int
    duplicate_count: int
    min_value: Any = None
    max_value: Any = None
    mean: float | None = None
    median: float | None = None
    std_dev: float | None = None
    top_values: list[dict[str, Any]] = Field(default_factory=list)
    masked: bool = False


class ProfileResult(BaseModel):
    """Dataset-wide profiling summary."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    profiled_at: datetime = Field(default_factory=utc_now)
    row_count: int
    column_count: int
    duplicate_row_count: int = 0
    data_type_distribution: dict[str, int] = Field(default_factory=dict)
    columns: list[ColumnProfile] = Field(default_factory=list)
    duration_ms: float = 0.0


class AnomalyFinding(BaseModel):
    """A single statistical anomaly warning (distinct from deterministic rule failures)."""

    model_config = ConfigDict(extra="forbid")

    metric_name: str
    column: str | None = None
    method: str  # z_score, iqr, pct_deviation, moving_average
    observed_value: float
    baseline_value: float | None = None
    threshold: float
    score: float
    severity: Severity = Severity.MEDIUM
    is_anomaly: bool = True
    message: str


class DimensionScore(BaseModel):
    """Score for a single data quality dimension (0-100)."""

    model_config = ConfigDict(extra="forbid")

    dimension: QualityDimension
    score: float | None = None
    weight: float
    effective_weight: float = 0.0
    rule_count: int = 0
    passed_rule_count: int = 0


class QualityScore(BaseModel):
    """Transparent weighted quality score across dimensions."""

    model_config = ConfigDict(extra="forbid")

    overall_score: float = Field(ge=0.0, le=100.0)
    dimensions: list[DimensionScore] = Field(default_factory=list)
    rule_scores: dict[str, float] = Field(default_factory=dict)
    methodology_version: str = "1.0"
    missing_dimensions: list[QualityDimension] = Field(default_factory=list)


class ExecutionRecord(BaseModel):
    """Complete execution payload persisted to metadata store and rendered in reports."""

    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(default_factory=new_execution_id)
    dataset_name: str
    engine: str = "pandas"
    started_at: datetime = Field(default_factory=utc_now)
    ended_at: datetime = Field(default_factory=utc_now)
    duration_ms: float = 0.0
    status: ExecutionStatus = ExecutionStatus.PASSED
    quality_gate_passed: bool = True
    quality_gate_reasons: list[str] = Field(default_factory=list)
    quality_score: QualityScore | None = None
    total_rules: int = 0
    passed_rules: int = 0
    failed_rules: int = 0
    rule_results: list[RuleResult] = Field(default_factory=list)
    reconciliation: ReconciliationResult | None = None
    schema_diff: SchemaDiff | None = None
    profile: ProfileResult | None = None
    anomalies: list[AnomalyFinding] = Field(default_factory=list)
    error_summary: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
