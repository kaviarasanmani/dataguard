"""Unit tests for source-to-target reconciliation across all edge cases."""

from __future__ import annotations

import pandas as pd
import pytest

from dataguard.config import ReconciliationConfig
from dataguard.exceptions import ReconciliationError
from dataguard.reconciliation.comparator import reconcile_pandas


def test_banking_demo_reconciliation_findings(
    source_transactions_df: pd.DataFrame,
    target_transactions_df: pd.DataFrame,
) -> None:
    """Both files have 5 rows, yet reconciliation must NOT mark them equivalent."""
    cfg = ReconciliationConfig(
        enabled=True,
        primary_key=["transaction_id"],
        compare_aggregates=True,
        aggregate_columns=["amount"],
    )
    res = reconcile_pandas(
        source_transactions_df,
        target_transactions_df,
        dataset_name="bank_transactions",
        config=cfg,
    )

    assert res.source_row_count == 5
    assert res.target_row_count == 5
    assert res.is_reconciled is False

    # 1. Duplicate TX002 in target
    assert res.target_duplicate_key_count == 1
    assert res.target_duplicate_keys == [{"transaction_id": "TX002"}]

    # 2. Missing TX005 in target
    assert res.missing_in_target_count == 1
    assert res.missing_in_target_keys == [{"transaction_id": "TX005"}]
    assert res.extra_in_target_count == 0

    # 3. Null customer_id on TX003 and negative amount on TX004
    mismatch_map = {(m.primary_key["transaction_id"], m.column): m for m in res.column_mismatches}
    assert ("TX003", "customer_id") in mismatch_map
    assert mismatch_map[("TX003", "customer_id")].difference_type == "NULL_MISMATCH"
    assert ("TX004", "amount") in mismatch_map
    assert mismatch_map[("TX004", "amount")].source_value == 2000
    assert mismatch_map[("TX004", "amount")].target_value == -2000

    # 4. Aggregate sum mismatch on amount (4750 vs 1650)
    sum_agg = next(a for a in res.aggregate_comparisons if a.column == "amount" and a.metric == "sum")
    assert sum_agg.source_value == 4750.0
    assert sum_agg.target_value == 1650.0
    assert sum_agg.within_tolerance is False


def test_reconciliation_extra_null_keys_and_numeric_tolerance() -> None:
    src = pd.DataFrame({"id": ["A", "B", None], "val": [10.0001, 20.0, 30.0]})
    tgt = pd.DataFrame({"id": ["A", "B", "C"], "val": [10.0002, 20.5, 40.0]})

    res = reconcile_pandas(
        src,
        tgt,
        dataset_name="tol_test",
        config=ReconciliationConfig(
            enabled=True,
            primary_key=["id"],
            numeric_tolerance=0.001,
            decimal_precision=4,
            compare_aggregates=False,
        ),
    )
    assert res.is_reconciled is False
    assert res.source_null_key_count == 1
    assert res.extra_in_target_count == 1
    assert res.extra_in_target_keys == [{"id": "C"}]
    # A is within 0.001 tolerance, B exceeds tolerance
    assert res.mismatched_row_count == 1
    assert res.column_mismatches[0].primary_key == {"id": "B"}
    assert res.column_mismatches[0].difference_type == "TOLERANCE_EXCEEDED"


def test_reconciliation_exact_match_with_hash_and_empty_datasets() -> None:
    df = pd.DataFrame({"k1": [1, 2], "k2": ["a", "b"], "v": [100, 200]})
    reordered = df.iloc[::-1].reset_index(drop=True)
    res = reconcile_pandas(
        df,
        reordered,
        dataset_name="exact",
        config=ReconciliationConfig(
            enabled=True, primary_key=["k1", "k2"], use_row_hash=True
        ),
    )
    assert res.is_reconciled is True
    assert res.hash_match is True

    empty = pd.DataFrame({"id": pd.Series(dtype="str"), "v": pd.Series(dtype="float64")})
    empty_res = reconcile_pandas(
        empty,
        empty.copy(),
        dataset_name="empty",
        config=ReconciliationConfig(enabled=True, primary_key=["id"]),
    )
    assert empty_res.is_reconciled is True
    assert empty_res.source_row_count == 0


def test_reconciliation_missing_key_raises_error() -> None:
    df = pd.DataFrame({"a": [1, 2]})
    with pytest.raises(ReconciliationError, match="missing from source"):
        reconcile_pandas(
            df,
            df,
            dataset_name="err",
            config=ReconciliationConfig(enabled=True, primary_key=["missing_pk"]),
        )
    with pytest.raises(ReconciliationError, match="at least one primary_key"):
        reconcile_pandas(
            df,
            df,
            dataset_name="err",
            config=ReconciliationConfig(enabled=True, primary_key=[]),
        )
