"""Column-level and hash-based field comparison for matched primary keys."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import numpy as np
import pandas as pd

from dataguard.core.models import ColumnMismatch
from dataguard.exceptions import ReconciliationError
from dataguard.validation.rules import MASKED_VALUE, to_python_scalar


@dataclass
class FieldComparisonSummary:
    """Output of column-level comparison on matched primary keys."""

    exact_match_count: int
    mismatched_row_count: int
    column_mismatches: list[ColumnMismatch]
    hash_match: bool | None = None


def _quantize_decimal(val: Any, precision: int) -> Decimal | None:
    if val is None or pd.isna(val):
        return None
    try:
        dec = Decimal(str(val))
        quantizer = Decimal("1") if precision == 0 else Decimal(f"1e-{precision}")
        return dec.quantize(quantizer, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


def _compute_dataset_hash(df: pd.DataFrame, primary_key: list[str], compare_columns: list[str]) -> str:
    """Compute a deterministic SHA-256 digest over key-sorted row hashes."""
    cols = primary_key + compare_columns
    if len(df) == 0:
        return hashlib.sha256(b"").hexdigest()
    ordered = df[cols].sort_values(by=primary_key, kind="mergesort").reset_index(drop=True)
    hashed = pd.util.hash_pandas_object(ordered, index=False)
    return hashlib.sha256(hashed.to_numpy(dtype=np.uint64).tobytes()).hexdigest()


def compare_fields_pandas(
    source_dedup: pd.DataFrame,
    target_dedup: pd.DataFrame,
    *,
    primary_key: list[str],
    compare_columns: list[str],
    numeric_tolerance: float = 0.0,
    decimal_precision: int | None = None,
    use_row_hash: bool = False,
    sensitive_columns: set[str] | None = None,
    max_samples: int = 100,
) -> FieldComparisonSummary:
    """Compare non-key columns for rows matched on primary key."""
    sensitive = sensitive_columns or set()
    hash_match: bool | None = None

    if use_row_hash and numeric_tolerance == 0.0 and decimal_precision is None:
        src_hash = _compute_dataset_hash(source_dedup, primary_key, compare_columns)
        tgt_hash = _compute_dataset_hash(target_dedup, primary_key, compare_columns)
        hash_match = (len(source_dedup) == len(target_dedup)) and (src_hash == tgt_hash)
        if hash_match:
            return FieldComparisonSummary(
                exact_match_count=len(source_dedup),
                mismatched_row_count=0,
                column_mismatches=[],
                hash_match=True,
            )

    try:
        merged = pd.merge(
            source_dedup[primary_key + compare_columns],
            target_dedup[primary_key + compare_columns],
            on=primary_key,
            how="inner",
            suffixes=("__src", "__tgt"),
        )
    except ValueError as exc:
        raise ReconciliationError(
            f"Incompatible primary key data types while merging on {primary_key}: {exc}"
        ) from exc

    if len(merged) == 0 or not compare_columns:
        return FieldComparisonSummary(
            exact_match_count=len(merged),
            mismatched_row_count=0,
            column_mismatches=[],
            hash_match=hash_match,
        )

    any_row_mismatch: Any = np.zeros(len(merged), dtype=bool)
    mismatches: list[ColumnMismatch] = []

    for col in compare_columns:
        src_s = merged[f"{col}__src"]
        tgt_s = merged[f"{col}__tgt"]

        src_na = src_s.isna()
        tgt_na = tgt_s.isna()
        both_na = src_na & tgt_na
        one_na = src_na ^ tgt_na

        col_diff_type: Any = np.full(len(merged), "", dtype=object)
        col_mismatch = one_na.to_numpy(dtype=bool).copy()
        col_diff_type[one_na.to_numpy(dtype=bool)] = "NULL_MISMATCH"

        both_present = ~(src_na | tgt_na)
        if both_present.any():
            is_numeric = (
                pd.api.types.is_numeric_dtype(src_s)
                and pd.api.types.is_numeric_dtype(tgt_s)
                and not pd.api.types.is_bool_dtype(src_s)
                and not pd.api.types.is_bool_dtype(tgt_s)
            )
            if is_numeric and decimal_precision is not None:
                for pos in np.flatnonzero(both_present.to_numpy(dtype=bool)):
                    s_dec = _quantize_decimal(src_s.iat[pos], decimal_precision)
                    t_dec = _quantize_decimal(tgt_s.iat[pos], decimal_precision)
                    if s_dec is None or t_dec is None:
                        if src_s.iat[pos] != tgt_s.iat[pos]:
                            col_mismatch[pos] = True
                            col_diff_type[pos] = "VALUE_MISMATCH"
                    elif abs(s_dec - t_dec) > Decimal(str(numeric_tolerance)):
                        col_mismatch[pos] = True
                        col_diff_type[pos] = (
                            "TOLERANCE_EXCEEDED" if numeric_tolerance > 0 else "VALUE_MISMATCH"
                        )
            elif is_numeric:
                diff = (src_s.astype(float) - tgt_s.astype(float)).abs()
                exceeded = (both_present & (diff > numeric_tolerance)).to_numpy(dtype=bool)
                col_mismatch |= exceeded
                col_diff_type[exceeded] = (
                    "TOLERANCE_EXCEEDED" if numeric_tolerance > 0 else "VALUE_MISMATCH"
                )
            else:
                neq = (both_present & (src_s.astype(str) != tgt_s.astype(str))).to_numpy(dtype=bool)
                col_mismatch |= neq
                col_diff_type[neq] = "VALUE_MISMATCH"

        col_mismatch &= ~both_na.to_numpy(dtype=bool)
        any_row_mismatch |= col_mismatch

        if len(mismatches) < max_samples and col_mismatch.any():
            remaining = max_samples - len(mismatches)
            for pos in np.flatnonzero(col_mismatch)[:remaining]:
                row_idx = int(pos)
                pk_dict = {
                    pk_col: (
                        MASKED_VALUE
                        if pk_col in sensitive
                        else to_python_scalar(merged[pk_col].iat[row_idx])
                    )
                    for pk_col in primary_key
                }
                s_val = MASKED_VALUE if col in sensitive else to_python_scalar(src_s.iat[row_idx])
                t_val = MASKED_VALUE if col in sensitive else to_python_scalar(tgt_s.iat[row_idx])
                mismatches.append(
                    ColumnMismatch(
                        primary_key=pk_dict,
                        column=col,
                        source_value=s_val,
                        target_value=t_val,
                        difference_type=str(col_diff_type[row_idx] or "VALUE_MISMATCH"),
                    )
                )

    mismatched_rows = int(any_row_mismatch.sum())
    exact_matches = int(len(merged) - mismatched_rows)
    return FieldComparisonSummary(
        exact_match_count=exact_matches,
        mismatched_row_count=mismatched_rows,
        column_mismatches=mismatches,
        hash_match=hash_match,
    )
