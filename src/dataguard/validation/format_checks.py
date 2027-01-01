"""Format, domain, and data-type evaluators: REGEX, ACCEPTED_VALUES, DATA_TYPE."""

from __future__ import annotations

import re
import time
from typing import Any

import pandas as pd

from dataguard.config import RuleConfig
from dataguard.core.models import RuleResult, RuleStatus
from dataguard.ingestion.schema_reader import normalize_dtype
from dataguard.validation.rules import (
    build_rule_result,
    extract_failed_references,
    missing_column_result,
)


def evaluate_regex(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Validate that non-null string values match a regular expression."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    pattern = str(rule.parameters["pattern"])
    full_match = bool(rule.parameters.get("full_match", True))
    allow_null = bool(rule.parameters.get("allow_null", True))
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        return build_rule_result(
            rule,
            total_records=len(df),
            failed_records=0,
            error_details=f"Invalid regular expression '{pattern}': {exc}",
            started_perf=started,
            status_override=RuleStatus.ERROR,
        )

    total = len(df)
    series = df[col]
    non_null = series.notna()
    str_vals = series.astype(str)
    if full_match:
        matches = str_vals.str.fullmatch(compiled, na=False)
    else:
        matches = str_vals.str.contains(compiled, regex=True, na=False)

    failed_mask = (non_null & ~matches) if allow_null else (~non_null | ~matches)
    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Value in '{col}' does not match pattern '{pattern}'",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={"pattern": pattern, "full_match": full_match},
        started_perf=started,
    )


def evaluate_accepted_values(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Validate that values belong to an allowed set."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    allowed = list(rule.parameters["values"])
    case_sensitive = bool(rule.parameters.get("case_sensitive", True))
    allow_null = bool(rule.parameters.get("allow_null", True))

    total = len(df)
    series = df[col]
    if not case_sensitive:
        allowed_set = {str(v).lower() for v in allowed}
        in_set = series.astype(str).str.lower().isin(allowed_set)
    else:
        in_set = series.isin(allowed)

    failed_mask = series.notna() & ~in_set if allow_null else series.isna() | ~in_set

    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Value in '{col}' is not in accepted set {allowed}",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={"accepted_values": allowed, "case_sensitive": case_sensitive},
        started_perf=started,
    )


def evaluate_data_type(
    df: pd.DataFrame,
    rule: RuleConfig,
    *,
    primary_key: list[str] | None = None,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 50,
    **_: Any,
) -> RuleResult:
    """Validate that a column matches a canonical or Pandas data type (or value-level parseability)."""
    started = time.perf_counter()
    col = rule.column
    if col is None or col not in df.columns:
        return missing_column_result(rule, started)

    expected_raw = str(rule.parameters["expected_type"])
    expected_norm = normalize_dtype(expected_raw)
    strict_dtype = bool(rule.parameters.get("strict_dtype", False))

    total = len(df)
    series = df[col]
    actual_raw = str(series.dtype)
    actual_norm = normalize_dtype(actual_raw)

    if strict_dtype:
        matched = actual_raw.lower() == expected_raw.lower() or actual_norm == expected_norm
        failed_count = 0 if matched else total
        return build_rule_result(
            rule,
            total_records=total,
            failed_records=failed_count,
            metadata={
                "expected_type": expected_norm,
                "actual_type": actual_norm,
                "actual_raw_dtype": actual_raw,
            },
            started_perf=started,
        )

    # Fast path: schema dtype already matches
    if actual_norm == expected_norm or (expected_norm == "float" and actual_norm == "integer"):
        return build_rule_result(
            rule,
            total_records=total,
            failed_records=0,
            metadata={
                "expected_type": expected_norm,
                "actual_type": actual_norm,
                "actual_raw_dtype": actual_raw,
            },
            started_perf=started,
        )

    # Value-level parseability check for string/object columns
    non_null = series.notna()
    if expected_norm == "integer":
        num = pd.to_numeric(series, errors="coerce")
        valid = num.notna() & (num % 1 == 0)
        failed_mask = non_null & ~valid
    elif expected_norm in ("float", "decimal"):
        num = pd.to_numeric(series, errors="coerce")
        failed_mask = non_null & num.isna()
    elif expected_norm in ("datetime", "date"):
        dt = pd.to_datetime(series, errors="coerce")
        failed_mask = non_null & dt.isna()
    elif expected_norm == "boolean":
        lowered = series.astype(str).str.strip().str.lower()
        failed_mask = non_null & ~lowered.isin({"true", "false", "1", "0", "yes", "no"})
    elif expected_norm == "string":
        failed_mask = pd.Series(False, index=df.index)
    else:
        failed_mask = pd.Series(True, index=df.index)

    refs = extract_failed_references(
        df,
        failed_mask,
        column=col,
        primary_key=primary_key,
        sensitive_columns=sensitive_columns,
        max_samples=max_samples,
        reason=f"Value in '{col}' cannot be represented as '{expected_norm}'",
    )
    return build_rule_result(
        rule,
        total_records=total,
        failed_records=int(failed_mask.sum()),
        failed_row_references=refs,
        metadata={
            "expected_type": expected_norm,
            "actual_type": actual_norm,
            "actual_raw_dtype": actual_raw,
        },
        started_perf=started,
    )
