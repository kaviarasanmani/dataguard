"""Unit tests exercising SparkEngine orchestration paths without requiring a JVM."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from dataguard.config import ReconciliationConfig, RuleConfig
from dataguard.core.models import RuleResult, RuleStatus, RuleType
from dataguard.core.registry import RuleRegistry
from dataguard.engines.spark_engine import SparkEngine
from dataguard.exceptions import ReconciliationError


class _Expr:
    """Minimal composable expression object simulating pyspark.sql.Column."""

    def __init__(self, name: str) -> None:
        self.name = name

    def isNull(self) -> _Expr:
        return _Expr(f"isNull({self.name})")

    def isNotNull(self) -> _Expr:
        return _Expr(f"isNotNull({self.name})")

    def cast(self, dtype: str) -> _Expr:
        return _Expr(f"cast({self.name},{dtype})")

    def rlike(self, pat: str) -> _Expr:
        return _Expr(f"rlike({self.name},{pat})")

    def isin(self, vals: list[Any]) -> _Expr:
        return _Expr(f"isin({self.name},{vals})")

    def alias(self, name: str) -> _Expr:
        return _Expr(name)

    def __lt__(self, other: Any) -> _Expr:
        return _Expr(f"{self.name}<{other}")

    def __le__(self, other: Any) -> _Expr:
        return _Expr(f"{self.name}<={other}")

    def __gt__(self, other: Any) -> _Expr:
        return _Expr(f"{self.name}>{other}")

    def __ge__(self, other: Any) -> _Expr:
        return _Expr(f"{self.name}>={other}")

    def __eq__(self, other: object) -> _Expr:  # type: ignore[override]
        return _Expr(f"{self.name}=={other}")

    def __ne__(self, other: object) -> _Expr:  # type: ignore[override]
        return _Expr(f"{self.name}!={other}")

    def __or__(self, other: Any) -> _Expr:
        return _Expr(f"({self.name}|{other})")

    def __and__(self, other: Any) -> _Expr:
        return _Expr(f"({self.name}&{other})")

    def __invert__(self) -> _Expr:
        return _Expr(f"~{self.name}")

    def __sub__(self, other: Any) -> _Expr:
        return _Expr(f"({self.name}-{other})")


class _FakeFunctions:
    @staticmethod
    def col(name: str) -> _Expr:
        return _Expr(name)

    @staticmethod
    def lit(val: Any) -> _Expr:
        return _Expr(str(val))

    @staticmethod
    def trim(expr: _Expr) -> _Expr:
        return _Expr(f"trim({expr.name})")

    @staticmethod
    def abs(expr: _Expr) -> _Expr:
        return _Expr(f"abs({expr.name})")


def _make_fake_spark_df(
    columns: list[str],
    total_count: int = 5,
    filtered_count: int = 1,
    sample_rows: list[dict[str, Any]] | None = None,
) -> MagicMock:
    df = MagicMock()
    df.columns = columns
    df.schema = SimpleNamespace(
        fields=[
            SimpleNamespace(
                name=c,
                dataType=SimpleNamespace(simpleString=lambda c=c: "double" if c == "amount" else "string"),
                nullable=True,
            )
            for c in columns
        ]
    )
    df.count.return_value = total_count

    filtered = MagicMock()
    filtered.columns = columns
    filtered.count.return_value = filtered_count
    rows = [SimpleNamespace(asDict=lambda recursive=True, r=r: r) for r in (sample_rows or [])]
    filtered.select.return_value.limit.return_value.collect.return_value = rows
    filtered.join.return_value = filtered
    df.filter.return_value = filtered

    grp = MagicMock()
    grp.count.return_value.filter.return_value.select.return_value = filtered
    df.groupBy.return_value = grp
    df.join.return_value = filtered
    return df


def test_spark_engine_evaluates_rules_and_custom_rule_without_jvm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reg = RuleRegistry()
    reg.register_custom_rule(
        "spark_custom",
        lambda data, rule: RuleResult(
            rule_id=rule.id,
            rule_name=rule.name,
            rule_type=rule.type,
            status=RuleStatus.PASSED,
            total_records=5,
            passed_records=5,
            failed_records=0,
        ),
    )
    engine = SparkEngine(spark=MagicMock(), registry=reg)
    monkeypatch.setattr(SparkEngine, "_functions", staticmethod(lambda: _FakeFunctions))

    df = _make_fake_spark_df(
        ["transaction_id", "customer_id", "amount", "status"],
        total_count=5,
        filtered_count=1,
        sample_rows=[{"transaction_id": "TX003", "customer_id": None}],
    )

    # NOT_NULL
    r1 = engine.evaluate_rule(
        df,
        RuleConfig(id="S1", name="nn", type=RuleType.NOT_NULL, column="customer_id"),
        primary_key=["transaction_id"],
    )
    assert r1.status == RuleStatus.FAILED
    assert r1.failed_records == 1
    assert r1.failed_row_references[0].primary_key == {"transaction_id": "TX003"}

    # ROW_COUNT
    r2 = engine.evaluate_rule(
        df, RuleConfig(id="S2", name="rc", type=RuleType.ROW_COUNT, parameters={"exact": 5})
    )
    assert r2.status == RuleStatus.PASSED

    # DATA_TYPE
    r3 = engine.evaluate_rule(
        df,
        RuleConfig(
            id="S3", name="dt", type=RuleType.DATA_TYPE, column="amount", parameters={"expected_type": "float"}
        ),
    )
    assert r3.status == RuleStatus.PASSED

    # Missing column -> ERROR
    r4 = engine.evaluate_rule(
        df, RuleConfig(id="S4", name="miss", type=RuleType.NOT_NULL, column="nonexistent")
    )
    assert r4.status == RuleStatus.ERROR

    # CUSTOM_PYTHON_RULE
    r5 = engine.evaluate_rule(
        df,
        RuleConfig(
            id="S5", name="cust", type=RuleType.CUSTOM_PYTHON_RULE, parameters={"function_name": "spark_custom"}
        ),
    )
    assert r5.status == RuleStatus.PASSED

    # Reconciliation missing primary key -> ReconciliationError
    with pytest.raises(ReconciliationError, match="missing from source"):
        engine.reconcile(
            df,
            df,
            dataset_name="tx",
            config=ReconciliationConfig(enabled=True, primary_key=["missing_pk"]),
        )
