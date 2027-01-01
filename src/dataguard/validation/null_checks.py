"""Completeness validation evaluators: NOT_NULL and NOT_EMPTY."""

from __future__ import annotations

import time
from typing import Any

import pandas as pd

from dataguard.config import RuleConfig
from dataguard.core.models import RuleResult
from dataguard.validation.rules import (
    build_rule_result,
    extract_failed_references,
    missing_column_result,
)


def evaluate_not_null(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Fail any record where the target column is NULL / NaN / NaT."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    total = len(df)
    failed_mask = df[col].isna()
    failed_count = int(failed_mask.sum())
    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Column '{col}' is null",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=failed_count,
        failed_row_references=refs,
        started_perf=started,
    )


def evaluate_not_empty(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Fail any record where the column is null, empty string, or whitespace-only."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    strip_ws = bool(rule.parameters.get("strip_whitespace", True))
    total = len(df)
    series = df[col]
    is_null = series.isna()
    non_null_str = series.astype(str)
    is_empty = non_null_str.str.strip().eq("") if strip_ws else non_null_str.eq("")
    failed_mask = is_null | is_empty
    failed_count = int(failed_mask.sum())
    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Column '{col}' is null or empty",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=failed_count,
        failed_row_references=refs,
        started_perf=started,
    )
