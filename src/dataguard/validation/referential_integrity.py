"""Referential integrity validation evaluator: REFERENTIAL_INTEGRITY."""

from __future__ import annotations

import time
from typing import Any

import pandas as pd

from dataguard.config import RuleConfig
from dataguard.core.models import RuleResult, RuleStatus
from dataguard.validation.rules import (
    build_rule_result,
    extract_failed_references,
    missing_column_result,
)


def evaluate_referential_integrity(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    reference_data: dict[str, Any] | None = None,
    **_: Any,
) -> RuleResult:
    """Validate that all non-null foreign key values exist in a reference dataset or value list."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    ref_col = str(rule.parameters["reference_column"])
    allow_null = bool(rule.parameters.get("allow_null", True))

    valid_values: set[Any]
    if "reference_values" in rule.parameters:
        valid_values = set(rule.parameters["reference_values"])
    else:
        ref_source_name = str(rule.parameters.get("reference_source", ""))
        if not reference_data or ref_source_name not in reference_data:
            return build_rule_result(
                rule,
                total_records=len(df),
                failed_records=0,
                error_details=(
                    f"Reference source '{ref_source_name}' was not provided for "
                    f"REFERENTIAL_INTEGRITY rule '{rule.id}'."
                ),
                started_perf=started,
                status_override=RuleStatus.ERROR,
            )
        ref_df = reference_data[ref_source_name]
        if not isinstance(ref_df, pd.DataFrame) or ref_col not in ref_df.columns:
            return build_rule_result(
                rule,
                total_records=len(df),
                failed_records=0,
                error_details=(
                    f"Reference column '{ref_col}' not found in reference source '{ref_source_name}'."
                ),
                started_perf=started,
                status_override=RuleStatus.ERROR,
            )
        valid_values = set(ref_df[ref_col].dropna().tolist())

    total = len(df)
    series = df[col]
    in_ref = series.isin(valid_values)
    failed_mask = (series.notna() & ~in_ref) if allow_null else (series.isna() | ~in_ref)

    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Foreign key value in '{col}' missing from reference '{ref_col}'",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={"reference_column": ref_col, "reference_cardinality": len(valid_values)},
        started_perf=started,
    )
