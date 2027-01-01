"""Numeric bound and table row-count evaluators: MIN_VALUE, MAX_VALUE, VALUE_RANGE, ROW_COUNT."""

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


def _coerce_numeric(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Return (numeric_series, unparseable_non_null_mask)."""
    numeric = pd.to_numeric(series, errors="coerce")
    unparseable = series.notna() & numeric.isna()
    return numeric, unparseable


def evaluate_min_value(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Validate that non-null numeric values are >= (or > if strict) min."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    min_val = float(rule.parameters["min"])
    strict = bool(rule.parameters.get("strict", False))
    allow_null = bool(rule.parameters.get("allow_null", True))

    total = len(df)
    numeric, unparseable = _coerce_numeric(df[col])
    below_min = (numeric <= min_val) if strict else (numeric < min_val)
    failed_mask = unparseable | below_min.fillna(False)
    if not allow_null:
        failed_mask = failed_mask | df[col].isna()

    op = ">" if strict else ">="
    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Value in '{col}' failed condition {op} {min_val}",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={"min": min_val, "strict": strict},
        started_perf=started,
    )


def evaluate_max_value(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Validate that non-null numeric values are <= (or < if strict) max."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    max_val = float(rule.parameters["max"])
    strict = bool(rule.parameters.get("strict", False))
    allow_null = bool(rule.parameters.get("allow_null", True))

    total = len(df)
    numeric, unparseable = _coerce_numeric(df[col])
    above_max = (numeric >= max_val) if strict else (numeric > max_val)
    failed_mask = unparseable | above_max.fillna(False)
    if not allow_null:
        failed_mask = failed_mask | df[col].isna()

    op = "<" if strict else "<="
    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Value in '{col}' failed condition {op} {max_val}",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={"max": max_val, "strict": strict},
        started_perf=started,
    )


def evaluate_value_range(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Validate that non-null numeric values fall within [min, max]."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    min_val = float(rule.parameters["min"])
    max_val = float(rule.parameters["max"])
    inclusive = bool(rule.parameters.get("inclusive", True))
    allow_null = bool(rule.parameters.get("allow_null", True))

    total = len(df)
    numeric, unparseable = _coerce_numeric(df[col])
    if inclusive:
        out_of_range = (numeric < min_val) | (numeric > max_val)
    else:
        out_of_range = (numeric <= min_val) | (numeric >= max_val)

    failed_mask = unparseable | out_of_range.fillna(False)
    if not allow_null:
        failed_mask = failed_mask | df[col].isna()

    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Value in '{col}' outside range [{min_val}, {max_val}]",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={"min": min_val, "max": max_val, "inclusive": inclusive},
        started_perf=started,
    )


def evaluate_row_count(
    df: pd.DataFrame,
    rule: RuleConfig,
    **_: Any,
) -> RuleResult:
    """Validate table-level row count against exact, min, and/or max bounds."""
    started = time.perf_counter()
    actual = len(df)
    exact = rule.parameters.get("exact")
    min_rows = rule.parameters.get("min")
    max_rows = rule.parameters.get("max")

    passed = True
    reasons: list[str] = []
    if exact is not None and actual != int(exact):
        passed = False
        reasons.append(f"expected exact {exact}, observed {actual}")
    if min_rows is not None and actual < int(min_rows):
        passed = False
        reasons.append(f"expected at least {min_rows}, observed {actual}")
    if max_rows is not None and actual > int(max_rows):
        passed = False
        reasons.append(f"expected at most {max_rows}, observed {actual}")

    return build_rule_result(
        rule,
        total_records=1,
        failed_records=0 if passed else 1,
        metadata={
            "actual_row_count": actual,
            "exact": exact,
            "min": min_rows,
            "max": max_rows,
            "failure_reason": "; ".join(reasons) if reasons else None,
        },
        started_perf=started,
    )
