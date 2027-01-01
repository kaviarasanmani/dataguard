"""Shared utilities for validation rule evaluators and row-reference masking."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
import pandas as pd

from dataguard.config import RuleConfig
from dataguard.core.models import (
    FailedRowReference,
    QualityDimension,
    RuleResult,
    RuleStatus,
)
from dataguard.core.registry import RuleRegistry

MASKED_VALUE = "***MASKED***"


def to_python_scalar(value: Any) -> Any:
    """Convert Pandas/NumPy scalar types cleanly to native JSON-serializable Python values."""
    if value is None:
        return None
    if isinstance(value, float):
        return None if math.isnan(value) else value
    if isinstance(value, (bool, int, str)):
        return value
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        f_val = float(value)
        return None if math.isnan(f_val) else f_val
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return str(value)


def resolve_dimension(rule: RuleConfig) -> QualityDimension:
    """Resolve effective quality dimension for a rule."""
    return rule.dimension or RuleRegistry.default_dimension(rule.type)


def extract_failed_references(
    df: pd.DataFrame,
    failed_mask: pd.Series,
    *,
    column: str | None = None,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    reason: str = "",
) -> list[FailedRowReference]:
    """Build bounded, privacy-safe references to rows failing a rule."""
    if max_samples <= 0 or not failed_mask.any():
        return []

    sensitive = sensitive_columns or set()
    pk_cols = [c for c in (primary_key or []) if c in df.columns]
    failing_positions = np.flatnonzero(failed_mask.to_numpy(dtype=bool))[:max_samples]

    refs: list[FailedRowReference] = []
    for pos in failing_positions:
        row_idx = int(pos)
        pk_dict: dict[str, Any] = {}
        for pk_col in pk_cols:
            if pk_col in sensitive:
                pk_dict[pk_col] = MASKED_VALUE
            else:
                pk_dict[pk_col] = to_python_scalar(df[pk_col].iat[row_idx])

        observed: Any = None
        if column is not None and column in df.columns:
            if column in sensitive:
                observed = MASKED_VALUE
            else:
                observed = to_python_scalar(df[column].iat[row_idx])

        refs.append(
            FailedRowReference(
                row_index=row_idx,
                primary_key=pk_dict,
                column=column,
                observed_value=observed,
                reason=reason,
            )
        )
    return refs


def build_rule_result(
    rule: RuleConfig,
    *,
    total_records: int,
    failed_records: int,
    failed_row_references: list[FailedRowReference] | None = None,
    error_details: str | None = None,
    metadata: dict[str, Any] | None = None,
    started_perf: float,
    status_override: RuleStatus | None = None,
) -> RuleResult:
    """Construct a standardized RuleResult with computed percentages and timing."""
    duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 3)
    passed = max(0, total_records - failed_records)
    failure_pct = round((failed_records / total_records) * 100.0, 4) if total_records > 0 else 0.0
    if status_override is not None:
        status = status_override
    elif error_details:
        status = RuleStatus.ERROR
    else:
        status = RuleStatus.PASSED if failed_records == 0 else RuleStatus.FAILED

    return RuleResult(
        rule_id=rule.id,
        rule_name=rule.name,
        rule_type=rule.type,
        description=rule.description,
        column=rule.column,
        severity=rule.severity,
        dimension=resolve_dimension(rule),
        status=status,
        total_records=total_records,
        passed_records=passed,
        failed_records=failed_records,
        failure_percentage=failure_pct,
        failed_row_references=failed_row_references or [],
        error_details=error_details,
        metadata=metadata or {},
        duration_ms=duration_ms,
    )


def missing_column_result(rule: RuleConfig, started_perf: float) -> RuleResult:
    """Return an ERROR RuleResult when a target column is missing from the DataFrame."""
    return build_rule_result(
        rule,
        total_records=0,
        failed_records=0,
        error_details=f"Column '{rule.column}' does not exist in dataset.",
        started_perf=started_perf,
        status_override=RuleStatus.ERROR,
    )
