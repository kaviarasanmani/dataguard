"""Property-based (Hypothesis), ValidateX adapter, and SparkEngine contract tests."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from dataguard.config import ReconciliationConfig, RuleConfig, SourceConfig
from dataguard.core.models import (
    QualityDimension,
    RuleResult,
    RuleStatus,
    RuleType,
    Severity,
)
from dataguard.engines.pandas_engine import PandasEngine
from dataguard.engines.spark_engine import SparkEngine
from dataguard.engines.validatex_adapter import ValidateXAdapter
from dataguard.exceptions import EngineError
from dataguard.monitoring.metrics import compute_quality_score
from dataguard.reconciliation.comparator import reconcile_pandas

# ---------------------------------------------------------------------------
# Property-based invariant tests (Hypothesis)
# ---------------------------------------------------------------------------


@settings(max_examples=40, deadline=None)
@given(keys=st.lists(st.integers(min_value=-1000, max_value=1000), unique=True, min_size=1, max_size=40))
def test_property_unique_rule_passes_when_all_non_null_keys_unique(keys: list[int]) -> None:
    df = pd.DataFrame({"id": keys + [None, None]})
    engine = PandasEngine()
    res = engine.evaluate_rule(
        df,
        RuleConfig(id="U1", name="uniq", type=RuleType.UNIQUE, column="id"),
    )
    assert res.status == RuleStatus.PASSED
    assert res.failed_records == 0


@settings(max_examples=30, deadline=None)
@given(
    rows=st.lists(
        st.tuples(
            st.integers(min_value=1, max_value=10_000),
            st.floats(min_value=-1e5, max_value=1e5, allow_nan=False, allow_infinity=False),
            st.sampled_from(["SUCCESS", "PENDING", "FAILED"]),
        ),
        min_size=1,
        max_size=30,
        unique_by=lambda t: t[0],
    )
)
def test_property_reconciliation_self_and_reordering_invariants(
    rows: list[tuple[int, float, str]],
) -> None:
    df = pd.DataFrame(rows, columns=["id", "amount", "status"])
    cfg = ReconciliationConfig(enabled=True, primary_key=["id"], numeric_tolerance=1e-9)

    # Invariant 1: dataset compared with itself has zero differences
    self_res = reconcile_pandas(df, df.copy(), dataset_name="prop", config=cfg)
    assert self_res.is_reconciled is True
    assert self_res.missing_in_target_count == 0
    assert self_res.mismatched_row_count == 0

    # Invariant 2: reordering rows does not alter key-based reconciliation
    reversed_df = df.iloc[::-1].reset_index(drop=True)
    reord_res = reconcile_pandas(df, reversed_df, dataset_name="prop", config=cfg)
    assert reord_res.is_reconciled is True
    assert reord_res.exact_match_count == len(df)


@settings(max_examples=40, deadline=None)
@given(
    pairs=st.lists(
        st.tuples(
            st.integers(min_value=1, max_value=1000),
            st.integers(min_value=0, max_value=1000),
            st.sampled_from(list(QualityDimension)),
        ),
        min_size=1,
        max_size=12,
    )
)
def test_property_quality_score_always_in_0_to_100(
    pairs: list[tuple[int, int, QualityDimension]],
) -> None:
    results: list[RuleResult] = []
    for idx, (total, raw_failed, dim) in enumerate(pairs):
        failed = min(raw_failed, total)
        results.append(
            RuleResult(
                rule_id=f"R{idx}",
                rule_name=f"rule_{idx}",
                rule_type=RuleType.NOT_NULL,
                dimension=dim,
                severity=Severity.HIGH,
                status=RuleStatus.PASSED if failed == 0 else RuleStatus.FAILED,
                total_records=total,
                passed_records=total - failed,
                failed_records=failed,
            )
        )
    score = compute_quality_score(results)
    assert 0.0 <= score.overall_score <= 100.0


# ---------------------------------------------------------------------------
# ValidateX adapter contract tests
# ---------------------------------------------------------------------------


def test_validatex_adapter_translation_and_unavailable_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = ValidateXAdapter(engine="pandas")

    assert adapter.translate_rule(RuleConfig(id="1", name="nn", type=RuleType.NOT_NULL, column="a")) == (
        "expect_column_to_not_be_null",
        "a",
        {},
    )
    assert adapter.translate_rule(
        RuleConfig(id="2", name="rng", type=RuleType.VALUE_RANGE, column="a", parameters={"min": 0, "max": 10})
    ) == (
        "expect_column_values_to_be_between",
        "a",
        {"min_value": 0, "max_value": 10, "strict_min": False, "strict_max": False},
    )
    assert adapter.supports_rule(
        RuleConfig(id="3", name="ne", type=RuleType.NOT_EMPTY, column="a")
    ) is False

    # Simulate ValidateX unavailable
    monkeypatch.setattr(
        adapter,
        "_import_validatex",
        lambda: (_ for _ in ()).throw(EngineError("ValidateX is not installed")),
    )
    with pytest.raises(EngineError, match="not installed"):
        adapter.evaluate_rule(
            pd.DataFrame({"a": [1, 2]}),
            RuleConfig(id="1", name="nn", type=RuleType.NOT_NULL, column="a"),
        )


def test_validatex_adapter_with_real_local_validatex_if_present() -> None:
    """Verify real ValidateX v1.4.0 integration against sibling ValidateX-main when present."""
    sibling_vx = Path(__file__).resolve().parents[3] / "ValidateX-main"
    if not sibling_vx.exists():
        pytest.skip("Local ValidateX-main repository not present in workspace.")

    added = False
    if str(sibling_vx) not in sys.path:
        sys.path.insert(0, str(sibling_vx))
        added = True
    try:
        engine = PandasEngine(use_validatex=True)
        df = pd.DataFrame(
            {
                "transaction_id": ["TX1", "TX2", "TX2"],
                "customer_id": ["C1", None, "C2"],
                "amount": [100, -50, 200],
            }
        )
        r_nn = engine.evaluate_rule(
            df,
            RuleConfig(id="VX1", name="cust_nn", type=RuleType.NOT_NULL, column="customer_id"),
        )
        assert r_nn.status == RuleStatus.FAILED
        assert r_nn.failed_records == 1
        assert r_nn.metadata["adapter"] == "validatex"

        r_min = engine.evaluate_rule(
            df,
            RuleConfig(
                id="VX2", name="amt_pos", type=RuleType.MIN_VALUE, column="amount", parameters={"min": 0}
            ),
        )
        assert r_min.status == RuleStatus.FAILED
        assert r_min.failed_records == 1

        # Unsupported rule (NOT_EMPTY) cleanly falls back to native DataGuard evaluator
        r_ne = engine.evaluate_rule(
            df,
            RuleConfig(id="NATIVE1", name="cust_ne", type=RuleType.NOT_EMPTY, column="customer_id"),
        )
        assert r_ne.status == RuleStatus.FAILED
        assert "adapter" not in r_ne.metadata
    finally:
        if added and str(sibling_vx) in sys.path:
            sys.path.remove(str(sibling_vx))


# ---------------------------------------------------------------------------
# SparkEngine unit/failure contract tests (runnable without Java/JVM)
# ---------------------------------------------------------------------------


def test_spark_engine_error_handling_and_schema_extraction() -> None:
    spark_eng = SparkEngine(spark=None)
    # Without pyspark installed, accessing spark property raises EngineError cleanly
    try:
        import pyspark  # noqa: F401
    except ImportError:
        with pytest.raises(EngineError, match="PySpark is not installed"):
            _ = spark_eng.spark

    # Verify extract_schema works on Spark-compatible schema object without collecting rows
    fake_field_1 = SimpleNamespace(
        name="transaction_id", dataType=SimpleNamespace(simpleString=lambda: "string"), nullable=False
    )
    fake_field_2 = SimpleNamespace(
        name="amount", dataType=SimpleNamespace(simpleString=lambda: "double"), nullable=True
    )
    fake_df = SimpleNamespace(
        schema=SimpleNamespace(fields=[fake_field_1, fake_field_2]),
        columns=["transaction_id", "amount"],
        count=MagicMock(side_effect=AssertionError("extract_schema must not call df.count()")),
    )
    snap = spark_eng.extract_schema(fake_df, "spark_tx")
    assert len(snap.columns) == 2
    assert snap.columns[0].data_type == "string"
    assert snap.columns[1].data_type == "float"

    # Missing file raises IngestionError cleanly
    from dataguard.exceptions import IngestionError

    with pytest.raises(IngestionError, match="not found"):
        spark_eng.load_source(SourceConfig(path="nonexistent_spark_file.csv"))
