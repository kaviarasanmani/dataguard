"""Count, key-set, duplicate-key, and null-key reconciliation for Pandas DataFrames."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from dataguard.validation.rules import MASKED_VALUE, to_python_scalar


@dataclass
class KeyReconciliationSummary:
    """Intermediate key-level comparison output."""

    source_row_count: int
    target_row_count: int
    matched_key_count: int
    missing_in_target_count: int
    extra_in_target_count: int
    source_duplicate_key_count: int
    target_duplicate_key_count: int
    source_null_key_count: int
    target_null_key_count: int
    missing_in_target_keys: list[dict[str, Any]]
    extra_in_target_keys: list[dict[str, Any]]
    source_duplicate_keys: list[dict[str, Any]]
    target_duplicate_keys: list[dict[str, Any]]
    source_dedup: pd.DataFrame
    target_dedup: pd.DataFrame


def _key_tuple_to_dict(
    key_tuple: tuple[Any, ...],
    primary_key: list[str],
    sensitive_columns: set[str],
) -> dict[str, Any]:
    return {
        col: (MASKED_VALUE if col in sensitive_columns else to_python_scalar(val))
        for col, val in zip(primary_key, key_tuple, strict=True)
    }


def _extract_key_tuples(df: pd.DataFrame, primary_key: list[str]) -> list[tuple[Any, ...]]:
    if len(df) == 0:
        return []
    return list(df[primary_key].itertuples(index=False, name=None))


def reconcile_keys_pandas(
    source_df: pd.DataFrame,
    target_df: pd.DataFrame,
    *,
    primary_key: list[str],
    sensitive_columns: set[str] | None = None,
    max_samples: int = 100,
) -> KeyReconciliationSummary:
    """Compare primary keys between source and target Pandas DataFrames.

    Detects null keys, duplicate keys on either side, missing target keys,
    and extra target keys without assuming equal row counts imply equivalence.
    """
    sensitive = sensitive_columns or set()
    src_null_mask = source_df[primary_key].isna().any(axis=1)
    tgt_null_mask = target_df[primary_key].isna().any(axis=1)

    src_valid = source_df.loc[~src_null_mask]
    tgt_valid = target_df.loc[~tgt_null_mask]

    src_dup_mask = src_valid.duplicated(subset=primary_key, keep=False)
    tgt_dup_mask = tgt_valid.duplicated(subset=primary_key, keep=False)

    # Distinct duplicated keys
    src_dup_unique_df = src_valid.loc[src_dup_mask, primary_key].drop_duplicates()
    tgt_dup_unique_df = tgt_valid.loc[tgt_dup_mask, primary_key].drop_duplicates()

    src_dup_tuples = _extract_key_tuples(src_dup_unique_df, primary_key)
    tgt_dup_tuples = _extract_key_tuples(tgt_dup_unique_df, primary_key)

    # Deduplicate (keep first) for key-set and field comparison of valid rows
    src_dedup = src_valid.drop_duplicates(subset=primary_key, keep="first")
    tgt_dedup = tgt_valid.drop_duplicates(subset=primary_key, keep="first")

    src_key_set = set(_extract_key_tuples(src_dedup, primary_key))
    tgt_key_set = set(_extract_key_tuples(tgt_dedup, primary_key))

    missing_keys = sorted(src_key_set - tgt_key_set, key=lambda t: tuple(str(x) for x in t))
    extra_keys = sorted(tgt_key_set - src_key_set, key=lambda t: tuple(str(x) for x in t))
    matched_keys = src_key_set & tgt_key_set

    return KeyReconciliationSummary(
        source_row_count=len(source_df),
        target_row_count=len(target_df),
        matched_key_count=len(matched_keys),
        missing_in_target_count=len(missing_keys),
        extra_in_target_count=len(extra_keys),
        source_duplicate_key_count=len(src_dup_tuples),
        target_duplicate_key_count=len(tgt_dup_tuples),
        source_null_key_count=int(src_null_mask.sum()),
        target_null_key_count=int(tgt_null_mask.sum()),
        missing_in_target_keys=[
            _key_tuple_to_dict(t, primary_key, sensitive) for t in missing_keys[:max_samples]
        ],
        extra_in_target_keys=[
            _key_tuple_to_dict(t, primary_key, sensitive) for t in extra_keys[:max_samples]
        ],
        source_duplicate_keys=[
            _key_tuple_to_dict(t, primary_key, sensitive) for t in src_dup_tuples[:max_samples]
        ],
        target_duplicate_keys=[
            _key_tuple_to_dict(t, primary_key, sensitive) for t in tgt_dup_tuples[:max_samples]
        ],
        source_dedup=src_dedup,
        target_dedup=tgt_dedup,
    )
