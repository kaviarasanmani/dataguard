"""Configuration models and safe YAML loader for DataGuard."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from dataguard.core.models import (
    QualityDimension,
    RuleType,
    SchemaPolicyAction,
    Severity,
)
from dataguard.exceptions import ConfigurationError, SecurityError

DEFAULT_DIMENSION_WEIGHTS: dict[QualityDimension, float] = {
    QualityDimension.COMPLETENESS: 0.25,
    QualityDimension.UNIQUENESS: 0.20,
    QualityDimension.VALIDITY: 0.25,
    QualityDimension.CONSISTENCY: 0.15,
    QualityDimension.ACCURACY: 0.10,
    QualityDimension.TIMELINESS: 0.05,
}


class SourceConfig(BaseModel):
    """Configuration for an input dataset source (CSV, Parquet, or SQL table)."""

    model_config = ConfigDict(extra="forbid")

    path: str | None = None
    format: Literal["csv", "parquet", "sql", "auto"] = "auto"
    encoding: str = "utf-8"
    delimiter: str = ","
    chunk_size: int | None = Field(default=None, gt=0)
    connection_url: str | None = None
    table: str | None = None
    query: str | None = None
    explicit_schema: dict[str, str] | None = None

    @model_validator(mode="after")
    def validate_source_fields(self) -> SourceConfig:
        if self.format == "sql" or self.connection_url is not None:
            if not self.connection_url:
                raise ValueError("SQL source requires 'connection_url'.")
            if not self.table and not self.query:
                raise ValueError("SQL source requires either 'table' or 'query'.")
        elif not self.path:
            raise ValueError("File-based source requires 'path'.")
        return self


class DatasetConfig(BaseModel):
    """Logical dataset metadata and source/target definitions."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    primary_key: list[str] = Field(default_factory=list)
    source: SourceConfig | None = None
    target: SourceConfig | None = None
    sensitive_columns: list[str] = Field(default_factory=list)
    reference_sources: dict[str, SourceConfig] = Field(default_factory=dict)


class EngineConfig(BaseModel):
    """Execution engine configuration."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["pandas", "spark"] = "pandas"
    use_validatex: bool = False
    spark_app_name: str = "DataGuard"
    spark_master: str = "local[*]"
    batch_size: int = Field(default=100_000, gt=0)


class RuleConfig(BaseModel):
    """Declarative validation rule configuration."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    type: RuleType
    column: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    severity: Severity = Severity.HIGH
    dimension: QualityDimension | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_rule_semantics(self) -> RuleConfig:
        table_level_types = {RuleType.ROW_COUNT, RuleType.CUSTOM_PYTHON_RULE}
        if self.type not in table_level_types and not self.column:
            raise ValueError(f"Rule '{self.id}' of type {self.type.value} requires a 'column'.")

        if self.type == RuleType.MIN_VALUE and "min" not in self.parameters:
            raise ValueError(f"Rule '{self.id}' (MIN_VALUE) requires parameter 'min'.")
        if self.type == RuleType.MAX_VALUE and "max" not in self.parameters:
            raise ValueError(f"Rule '{self.id}' (MAX_VALUE) requires parameter 'max'.")
        if self.type == RuleType.VALUE_RANGE:
            if "min" not in self.parameters or "max" not in self.parameters:
                raise ValueError(
                    f"Rule '{self.id}' (VALUE_RANGE) requires both 'min' and 'max' parameters."
                )
            if self.parameters["min"] > self.parameters["max"]:
                raise ValueError(
                    f"Rule '{self.id}' (VALUE_RANGE) has 'min' greater than 'max'."
                )
        if self.type == RuleType.REGEX and "pattern" not in self.parameters:
            raise ValueError(f"Rule '{self.id}' (REGEX) requires parameter 'pattern'.")
        if self.type == RuleType.ACCEPTED_VALUES:
            vals = self.parameters.get("values")
            if not isinstance(vals, list) or len(vals) == 0:
                raise ValueError(
                    f"Rule '{self.id}' (ACCEPTED_VALUES) requires non-empty list parameter 'values'."
                )
        if self.type == RuleType.DATA_TYPE and "expected_type" not in self.parameters:
            raise ValueError(f"Rule '{self.id}' (DATA_TYPE) requires parameter 'expected_type'.")
        if self.type == RuleType.REFERENTIAL_INTEGRITY:
            if "reference_column" not in self.parameters:
                raise ValueError(
                    f"Rule '{self.id}' (REFERENTIAL_INTEGRITY) requires 'reference_column'."
                )
            if (
                "reference_values" not in self.parameters
                and "reference_source" not in self.parameters
            ):
                raise ValueError(
                    f"Rule '{self.id}' (REFERENTIAL_INTEGRITY) requires 'reference_source' or 'reference_values'."
                )
        if self.type == RuleType.CUSTOM_PYTHON_RULE:
            if "code" in self.parameters or "lambda" in self.parameters or "expr" in self.parameters:
                raise SecurityError(
                    f"Rule '{self.id}' cannot execute inline Python code from configuration. "
                    "Register custom Python rules programmatically via RuleRegistry.register_custom_rule()."
                )
            if "function_name" not in self.parameters:
                raise ValueError(
                    f"Rule '{self.id}' (CUSTOM_PYTHON_RULE) requires parameter 'function_name' "
                    "referring to a pre-registered Python callable."
                )
        if self.type == RuleType.ROW_COUNT and not any(
            k in self.parameters for k in ("exact", "min", "max")
        ):
            raise ValueError(
                f"Rule '{self.id}' (ROW_COUNT) requires at least one of 'exact', 'min', or 'max'."
            )
        return self


class ValidationConfig(BaseModel):
    """Validation rule suite configuration."""

    model_config = ConfigDict(extra="forbid")

    rules: list[RuleConfig] = Field(default_factory=list)
    max_failed_row_samples: int = Field(default=50, ge=0, le=10_000)

    @model_validator(mode="after")
    def validate_unique_rule_ids(self) -> ValidationConfig:
        seen: set[str] = set()
        for rule in self.rules:
            if rule.id in seen:
                raise ValueError(f"Duplicate rule id '{rule.id}' in validation configuration.")
            seen.add(rule.id)
        return self


class ReconciliationConfig(BaseModel):
    """Source-to-target reconciliation configuration."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    primary_key: list[str] = Field(default_factory=list)
    compare_columns: list[str] | None = None
    exclude_columns: list[str] = Field(default_factory=list)
    numeric_tolerance: float = Field(default=0.0, ge=0.0)
    decimal_precision: int | None = Field(default=None, ge=0, le=28)
    compare_aggregates: bool = True
    aggregate_columns: list[str] | None = None
    use_row_hash: bool = False
    max_sample_mismatches: int = Field(default=100, ge=1, le=10_000)


class SchemaPolicyConfig(BaseModel):
    """Policy governing schema validation and drift detection."""

    model_config = ConfigDict(extra="forbid")

    expected_columns: dict[str, str] | None = None
    check_order: bool = False
    on_new_column: SchemaPolicyAction = SchemaPolicyAction.WARN
    on_removed_column: SchemaPolicyAction = SchemaPolicyAction.FAIL
    on_type_change: SchemaPolicyAction = SchemaPolicyAction.FAIL
    on_nullable_change: SchemaPolicyAction = SchemaPolicyAction.WARN
    on_order_change: SchemaPolicyAction = SchemaPolicyAction.IGNORE


class AnomalyConfig(BaseModel):
    """Statistical anomaly detection configuration."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    z_score_threshold: float = Field(default=3.0, gt=0.0)
    iqr_multiplier: float = Field(default=1.5, gt=0.0)
    pct_deviation_threshold: float = Field(default=0.25, gt=0.0)
    moving_average_window: int = Field(default=5, ge=2)
    min_history_points: int = Field(default=3, ge=2)


class ScoringConfig(BaseModel):
    """Configurable dimension weights for quality scoring."""

    model_config = ConfigDict(extra="forbid")

    weights: dict[QualityDimension, float] = Field(
        default_factory=lambda: dict(DEFAULT_DIMENSION_WEIGHTS)
    )

    @model_validator(mode="after")
    def validate_weights(self) -> ScoringConfig:
        if any(w < 0 for w in self.weights.values()):
            raise ValueError("Scoring weights must be non-negative.")
        if sum(self.weights.values()) <= 0:
            raise ValueError("Sum of scoring weights must be positive.")
        return self


class QualityGateConfig(BaseModel):
    """Deployment / pipeline pass-fail gate thresholds."""

    model_config = ConfigDict(extra="forbid")

    minimum_score: float = Field(default=90.0, ge=0.0, le=100.0)
    fail_on_critical: bool = True
    fail_on_reconciliation_mismatch: bool = False
    fail_on_schema_drift: bool = True


class StorageConfig(BaseModel):
    """Metadata persistence configuration."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(
        default_factory=lambda: os.environ.get(
            "DATAGUARD_DB_URL", "sqlite:///./.dataguard/dataguard.db"
        )
    )
    echo: bool = False


class ReportingConfig(BaseModel):
    """Report output and privacy controls."""

    model_config = ConfigDict(extra="forbid")

    output_dir: str = "reports"
    mask_sensitive_columns: list[str] = Field(default_factory=list)
    max_failed_row_samples: int = Field(default=50, ge=0, le=10_000)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name)
    if not raw or not raw.strip():
        return list(default)
    return [part.strip() for part in raw.split(",") if part.strip()]


class ApiSecurityConfig(BaseModel):
    """Security controls for the FastAPI service."""

    model_config = ConfigDict(extra="forbid")

    api_key: str | None = Field(
        default_factory=lambda: os.environ.get("DATAGUARD_API_KEY") or None
    )
    require_auth: bool = Field(
        default_factory=lambda: _env_bool("DATAGUARD_REQUIRE_AUTH", False)
    )
    allowed_data_dirs: list[str] = Field(
        default_factory=lambda: _env_list("DATAGUARD_ALLOWED_DATA_DIRS", ["datasets"])
    )


class DataGuardConfig(BaseModel):
    """Top-level DataGuard configuration object."""

    model_config = ConfigDict(extra="forbid")

    dataset: DatasetConfig
    engine: EngineConfig = Field(default_factory=EngineConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    reconciliation: ReconciliationConfig = Field(default_factory=ReconciliationConfig)
    schema_policy: SchemaPolicyConfig = Field(default_factory=SchemaPolicyConfig)
    anomaly_detection: AnomalyConfig = Field(default_factory=AnomalyConfig)
    scoring: ScoringConfig = Field(default_factory=ScoringConfig)
    quality_gate: QualityGateConfig = Field(default_factory=QualityGateConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    reporting: ReportingConfig = Field(default_factory=ReportingConfig)
    api_security: ApiSecurityConfig = Field(default_factory=ApiSecurityConfig)


def _expand_env_vars(obj: Any) -> Any:
    """Recursively expand ``${ENV_VAR}`` placeholders in string values."""
    if isinstance(obj, str):
        return os.path.expandvars(obj)
    if isinstance(obj, list):
        return [_expand_env_vars(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _expand_env_vars(v) for k, v in obj.items()}
    return obj


def load_config(path: str | Path) -> DataGuardConfig:
    """Safely parse and validate a YAML DataGuard configuration file."""
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigurationError(f"Configuration file not found: {config_path}")
    if not config_path.is_file():
        raise ConfigurationError(f"Configuration path is not a file: {config_path}")

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        raw_data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Failed to parse YAML configuration '{config_path}': {exc}") from exc
    except OSError as exc:
        raise ConfigurationError(f"Failed to read configuration file '{config_path}': {exc}") from exc

    if not isinstance(raw_data, dict):
        raise ConfigurationError(
            f"Configuration file '{config_path}' must contain a top-level YAML mapping."
        )

    expanded = _expand_env_vars(raw_data)
    try:
        return cast(DataGuardConfig, DataGuardConfig.model_validate(expanded))
    except SecurityError:
        raise
    except ValidationError as exc:
        formatted = "; ".join(
            f"{'.'.join(str(loc) for loc in err['loc'])}: {err['msg']}"
            for err in exc.errors()
        )
        raise ConfigurationError(
            f"Invalid configuration in '{config_path}': {formatted}",
            details={"errors": exc.errors()},
        ) from exc
