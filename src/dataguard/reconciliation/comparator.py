"""Source-to-target reconciliation orchestrator."""

from __future__ import annotations

import time

import pandas as pd

from dataguard.config import ReconciliationConfig
from dataguard.core.models import ReconciliationResult
from dataguard.exceptions import ReconciliationError
from dataguard.reconciliation.aggregate_reconciliation import compare_aggregates_pandas
from dataguard.reconciliation.count_reconciliation import reconcile_keys_pandas
from dataguard.reconciliation.field_comparison import compare_fields_pandas


def reconcile_pandas(
    source_df: pd.DataFrame,
    target_df: pd.DataFrame,
    *,
    dataset_name: str,
    config: ReconciliationConfig,
    sensitive_columns: set[str] | None = None,
) -> ReconciliationResult:
    """Execute complete source-to-target reconciliation on Pandas DataFrames."""
    started = time.perf_counter()
    pk = list(config.primary_key)
    if not pk:
        raise ReconciliationError(
            "Reconciliation requires at least one primary_key column."
        )

    missing_src_pk = [c for c in pk if c not in source_df.columns]
    missing_tgt_pk = [c for c in pk if c not in target_df.columns]
    if missing_src_pk:
        raise ReconciliationError(
            f"Primary key column(s) missing from source dataset: {', '.join(missing_src_pk)}"
        )
    if missing_tgt_pk:
        raise ReconciliationError(
            f"Primary key column(s) missing from target dataset: {', '.join(missing_tgt_pk)}"
        )

    source_cols = list(source_df.columns)
    target_cols = list(target_df.columns)
    source_only = [c for c in source_cols if c not in target_cols]
    target_only = [c for c in target_cols if c not in source_cols]
    common_non_key = [c for c in source_cols if c in target_cols and c not in pk]

    if config.compare_columns is not None:
        missing_cmp = [
            c for c in config.compare_columns if c not in source_cols or c not in target_cols
        ]
        if missing_cmp:
            raise ReconciliationError(
                f"Configured compare_columns missing from source or target: {', '.join(missing_cmp)}"
            )
        compare_cols = [
            c for c in config.compare_columns if c not in pk and c not in config.exclude_columns
        ]
    else:
        compare_cols = [c for c in common_non_key if c not in config.exclude_columns]

    key_summary = reconcile_keys_pandas(
        source_df,
        target_df,
        primary_key=pk,
        sensitive_columns=sensitive_columns,
        max_samples=config.max_sample_mismatches,
    )

    field_summary = compare_fields_pandas(
        key_summary.source_dedup,
        key_summary.target_dedup,
        primary_key=pk,
        compare_columns=compare_cols,
        numeric_tolerance=config.numeric_tolerance,
        decimal_precision=config.decimal_precision,
        use_row_hash=config.use_row_hash,
        sensitive_columns=sensitive_columns,
        max_samples=config.max_sample_mismatches,
    )

    aggregates = (
        compare_aggregates_pandas(
            source_df,
            target_df,
            columns=config.aggregate_columns,
            numeric_tolerance=config.numeric_tolerance,
        )
        if config.compare_aggregates
        else []
    )

    agg_ok = all(a.within_tolerance for a in aggregates)
    is_reconciled = (
        key_summary.source_row_count == key_summary.target_row_count
        and key_summary.missing_in_target_count == 0
        and key_summary.extra_in_target_count == 0
        and key_summary.source_duplicate_key_count == 0
        and key_summary.target_duplicate_key_count == 0
        and key_summary.source_null_key_count == 0
        and key_summary.target_null_key_count == 0
        and field_summary.mismatched_row_count == 0
        and agg_ok
    )

    duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
    return ReconciliationResult(
        dataset_name=dataset_name,
        primary_key=pk,
        source_row_count=key_summary.source_row_count,
        target_row_count=key_summary.target_row_count,
        matched_key_count=key_summary.matched_key_count,
        exact_match_count=field_summary.exact_match_count,
        missing_in_target_count=key_summary.missing_in_target_count,
        extra_in_target_count=key_summary.extra_in_target_count,
        source_duplicate_key_count=key_summary.source_duplicate_key_count,
        target_duplicate_key_count=key_summary.target_duplicate_key_count,
        source_null_key_count=key_summary.source_null_key_count,
        target_null_key_count=key_summary.target_null_key_count,
        mismatched_row_count=field_summary.mismatched_row_count,
        missing_in_target_keys=key_summary.missing_in_target_keys,
        extra_in_target_keys=key_summary.extra_in_target_keys,
        source_duplicate_keys=key_summary.source_duplicate_keys,
        target_duplicate_keys=key_summary.target_duplicate_keys,
        column_mismatches=field_summary.column_mismatches,
        aggregate_comparisons=aggregates,
        compared_columns=compare_cols,
        source_only_columns=source_only,
        target_only_columns=target_only,
        hash_match=field_summary.hash_match,
        is_reconciled=is_reconciled,
        duration_ms=duration_ms,
    )
