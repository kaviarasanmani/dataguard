"""Regression tests for critical and high defects uncovered during production-readiness audit."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from dataguard.api.app import create_app
from dataguard.config import (
    ApiSecurityConfig,
    DataGuardConfig,
    DatasetConfig,
    ReconciliationConfig,
    RuleConfig,
)
from dataguard.core.execution import ExecutionManager
from dataguard.core.models import RuleStatus, RuleType
from dataguard.engines.pandas_engine import PandasEngine
from dataguard.engines.spark_engine import SparkEngine
from dataguard.engines.validatex_adapter import ValidateXAdapter
from dataguard.exceptions import ReconciliationError
from dataguard.reconciliation.comparator import reconcile_pandas

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_reconciliation_boolean_not_masked_by_numeric_tolerance() -> None:
    src = pd.DataFrame({"id": ["A", "B"], "is_active": [True, False]})
    tgt = pd.DataFrame({"id": ["A", "B"], "is_active": [False, False]})

    res = reconcile_pandas(
        src,
        tgt,
        dataset_name="bool_recon",
        config=ReconciliationConfig(
            enabled=True,
            primary_key=["id"],
            numeric_tolerance=5.0,
            compare_aggregates=False,
        ),
    )
    assert res.is_reconciled is False
    assert res.mismatched_row_count == 1
    assert res.column_mismatches[0].column == "is_active"
    assert res.column_mismatches[0].difference_type == "VALUE_MISMATCH"


def test_reconciliation_incompatible_pk_dtypes_raises_reconciliation_error() -> None:
    src = pd.DataFrame({"id": [1, 2], "val": [10, 20]})
    tgt = pd.DataFrame({"id": ["1", "2"], "val": [10, 20]})

    with pytest.raises(ReconciliationError, match="Incompatible primary key data types"):
        reconcile_pandas(
            src,
            tgt,
            dataset_name="pk_mismatch",
            config=ReconciliationConfig(enabled=True, primary_key=["id"]),
        )


def test_validatex_adapter_exact_api_kwargs_and_parity() -> None:
    adapter = ValidateXAdapter(engine="pandas")
    # Strict DATA_TYPE maps to ValidateX's `expected_type` (not `type_`)
    dt_rule = RuleConfig(
        id="DT1",
        name="int_type",
        type=RuleType.DATA_TYPE,
        column="amount",
        parameters={"expected_type": "integer", "strict_dtype": True},
    )
    assert adapter.supports_rule(dt_rule) is True
    assert adapter.translate_rule(dt_rule) == (
        "expect_column_values_to_be_of_type",
        "amount",
        {"expected_type": "int"},
    )

    # Full-match REGEX gets anchored for ValidateX's re.search() semantics
    re_rule = RuleConfig(
        id="RE1",
        name="tx_code",
        type=RuleType.REGEX,
        column="id",
        parameters={"pattern": r"TX\d{3}", "full_match": True},
    )
    assert adapter.translate_rule(re_rule) == (
        "expect_column_values_to_match_regex",
        "id",
        {"regex": r"^(?:TX\d{3})$"},
    )

    # allow_null=False cleanly falls back to native engine
    nn_min = RuleConfig(
        id="MN1",
        name="min_no_null",
        type=RuleType.MIN_VALUE,
        column="amount",
        parameters={"min": 0, "allow_null": False},
    )
    assert adapter.supports_rule(nn_min) is False

    # Verify against real sibling ValidateX-main when present
    sibling_vx = PROJECT_ROOT.parent / "ValidateX-main"
    if not sibling_vx.exists():
        pytest.skip("ValidateX-main not present")

    added = False
    if str(sibling_vx) not in sys.path:
        sys.path.insert(0, str(sibling_vx))
        added = True
    try:
        eng = PandasEngine(use_validatex=True)
        df = pd.DataFrame(
            {
                "id": ["TX001", "TX002_EXTRA", None, None],
                "amount": [10, 20, 30, 40],
            }
        )
        # DATA_TYPE strict passes on int64
        res_dt = eng.evaluate_rule(df, dt_rule)
        assert res_dt.status == RuleStatus.PASSED
        assert res_dt.metadata["adapter"] == "validatex"

        # REGEX full_match fails TX002_EXTRA
        res_re = eng.evaluate_rule(df, re_rule)
        assert res_re.status == RuleStatus.FAILED
        assert res_re.failed_records == 1

        # UNIQUE with ignore_nulls=True passes despite two None values
        res_u = eng.evaluate_rule(
            df,
            RuleConfig(id="U1", name="uniq", type=RuleType.UNIQUE, column="id"),
        )
        assert res_u.status == RuleStatus.PASSED
        assert res_u.metadata["adapter"] == "validatex"
    finally:
        if added and str(sibling_vx) in sys.path:
            sys.path.remove(str(sibling_vx))


def test_api_security_env_defaults_spark_rejection_and_json_report_trend(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATAGUARD_REQUIRE_AUTH", "true")
    monkeypatch.setenv("DATAGUARD_API_KEY", "env-key-123")
    monkeypatch.setenv("DATAGUARD_ALLOWED_DATA_DIRS", str(PROJECT_ROOT / "datasets"))

    cfg = ApiSecurityConfig()
    assert cfg.require_auth is True
    assert cfg.api_key == "env-key-123"
    assert cfg.allowed_data_dirs == [str(PROJECT_ROOT / "datasets")]

    api = create_app(db_url=f"sqlite:///{tmp_path / 'sec.db'}", security_config=cfg)
    headers = {"X-API-Key": "env-key-123"}
    with TestClient(api) as client:
        # Configs dir is NOT readable via API by default
        resp_cfg = client.post(
            "/api/v1/profile",
            headers=headers,
            json={
                "dataset_name": "cfg_leak",
                "file_path": str(PROJECT_ROOT / "configs" / "bank_transactions.yaml"),
            },
        )
        assert resp_cfg.status_code == 403

        # Requesting spark engine over inline JSON API returns 400 (not 500)
        resp_spark = client.post(
            "/api/v1/validate",
            headers=headers,
            json={
                "dataset_name": "spark_req",
                "records": [{"id": 1}],
                "rules": [{"id": "R1", "name": "nn", "type": "NOT_NULL", "column": "id"}],
                "engine": "spark",
            },
        )
        assert resp_spark.status_code == 400

        # Valid JSON report includes quality_trend
        r1 = client.post(
            "/api/v1/validate",
            headers=headers,
            json={
                "dataset_name": "trend_ds",
                "records": [{"id": 1}],
                "rules": [{"id": "R1", "name": "nn", "type": "NOT_NULL", "column": "id"}],
            },
        )
        assert r1.status_code == 200
        exec_id = r1.json()["execution_id"]
        rep = client.get(f"/api/v1/executions/{exec_id}/report?format=json", headers=headers)
        assert rep.status_code == 200
        assert "quality_trend" in rep.json()


def test_execution_manager_surfaces_iqr_outliers_and_spark_custom_rule_error() -> None:
    df = pd.DataFrame({"amount": [10, 11, 12, 13, 14, 15, 50_000]})
    rec = ExecutionManager().run_config(
        DataGuardConfig(dataset=DatasetConfig(name="iqr_check")),
        data=df,
        persist=False,
        run_anomaly_check=True,
    )
    assert any(a.metric_name == "numeric_outliers" and a.column == "amount" for a in rec.anomalies)

    # SparkEngine unregistered custom rule returns ERROR RuleResult instead of raising
    spark_eng = SparkEngine(spark=MagicMock())
    res = spark_eng.evaluate_rule(
        MagicMock(),
        RuleConfig(
            id="SC1",
            name="missing_fn",
            type=RuleType.CUSTOM_PYTHON_RULE,
            parameters={"function_name": "unregistered_fn"},
        ),
    )
    assert res.status == RuleStatus.ERROR
    assert "unregistered_fn" in (res.error_details or "")
