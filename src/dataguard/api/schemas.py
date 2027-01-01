"""Pydantic request and response schemas for the DataGuard REST API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from dataguard.config import RuleConfig
from dataguard.core.models import (
    ExecutionRecord,
    ProfileResult,
    ReconciliationResult,
)


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = "ok"
    version: str
    engines: list[str]
    validatex_available: bool


class DatasetsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datasets: list[str]
    total: int


class ValidateRequest(BaseModel):
    """Validate either inline rows or a file inside configured allowed_data_dirs."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(min_length=1)
    records: list[dict[str, Any]] | None = None
    file_path: str | None = None
    primary_key: list[str] = Field(default_factory=list)
    rules: list[RuleConfig] = Field(min_length=1)
    engine: Literal["pandas", "spark"] = "pandas"
    use_validatex: bool = False
    minimum_score: float = Field(default=90.0, ge=0.0, le=100.0)
    fail_on_critical: bool = True
    sensitive_columns: list[str] = Field(default_factory=list)
    persist: bool = True


class ReconcileRequest(BaseModel):
    """Reconcile source and target datasets (inline rows or sandboxed file paths)."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(min_length=1)
    primary_key: list[str] = Field(min_length=1)
    source_records: list[dict[str, Any]] | None = None
    target_records: list[dict[str, Any]] | None = None
    source_path: str | None = None
    target_path: str | None = None
    compare_columns: list[str] | None = None
    numeric_tolerance: float = Field(default=0.0, ge=0.0)
    decimal_precision: int | None = Field(default=None, ge=0, le=28)
    compare_aggregates: bool = True
    use_row_hash: bool = False
    sensitive_columns: list[str] = Field(default_factory=list)


class ProfileRequest(BaseModel):
    """Profile a dataset (inline rows or sandboxed file path)."""

    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(min_length=1)
    records: list[dict[str, Any]] | None = None
    file_path: str | None = None
    sensitive_columns: list[str] = Field(default_factory=list)


class PaginatedExecutionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ExecutionRecord]
    limit: int
    offset: int
    count: int


class DatasetQualityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str
    latest_execution_id: str | None = None
    latest_score: float | None = None
    latest_status: str | None = None
    trend: list[dict[str, Any]] = Field(default_factory=list)


class ReconcileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reconciliation: ReconciliationResult


class ProfileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: ProfileResult
