"""Uniqueness validation evaluator: UNIQUE."""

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


def evaluate_unique(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Verify all values in a column (or compound columns) are unique.

    By default ``ignore_nulls=True`` (SQL UNIQUE semantics: NULLs do not collide).
    Every occurrence of a duplicated value is flagged in ``failed_row_references``
    so engineers can inspect all colliding rows, while ``failed_records`` reports
    the count of duplicate rows (all rows participating in a duplicate group or
    excess occurrences depending on ``mark_all_duplicates``, default True).
    """
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    ignore_nulls = bool(rule.parameters.get("ignore_nulls", True))
    mark_all = bool(rule.parameters.get("mark_all_duplicates", True))
    keep_mode: Any = False if mark_all else "first"

    total = len(df)
    series = df[col]
    dup_mask = series.duplicated(keep=keep_mode)
    if ignore_nulls:
        dup_mask = dup_mask & series.notna()

    failed_count = int(dup_mask.sum())
    distinct_dup_values = int(series[dup_mask].nunique(dropna=True))
    refs = extract_failed_references(
        df,
        dup_mask,
        column=col,
        primary_key=primary_key or [col],
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Duplicate value detected in '{col}'",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=failed_count,
        failed_row_references=refs,
        metadata={"distinct_duplicate_values": distinct_dup_values},
        started_perf=started,
    )
