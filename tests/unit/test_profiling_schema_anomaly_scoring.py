"""Unit tests for profiling, schema drift detection, anomaly detection, and quality scoring."""

from __future__ import annotations

import pandas as pd

from dataguard.anomaly.detector import AnomalyDetector
from dataguard.anomaly.thresholds import (
    check_iqr,
    check_moving_average,
    check_percentage_deviation,
    check_z_score,
)
from dataguard.config import AnomalyConfig, SchemaPolicyConfig, ScoringConfig
from dataguard.core.models import (
    ColumnProfile,
    ColumnSchema,
    ExecutionStatus,
    ProfileResult,
    QualityDimension,
    RuleResult,
    RuleStatus,
    RuleType,
    SchemaPolicyAction,
    SchemaSnapshot,
)
from dataguard.monitoring.metrics import compute_quality_score
from dataguard.profiling.profiler import profile_pandas_dataframe
from dataguard.schema.drift_detector import detect_schema_drift
from dataguard.schema.validator import validate_expected_schema
from dataguard.validation.rules import MASKED_VALUE


def test_profiling_statistics_and_sensitive_masking() -> None:
    df = pd.DataFrame(
        {
            "amount": [10.0, 20.0, 30.0, None],
            "email": ["a@x.com", "b@x.com", "a@x.com", "c@x.com"],
            "created_at": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]),
        }
    )
    prof = profile_pandas_dataframe(df, dataset_name="orders", sensitive_columns={"email"})
    assert prof.row_count == 4
    assert prof.column_count == 3
    cols = {c.name: c for c in prof.columns}

    assert cols["amount"].null_count == 1
    assert cols["amount"].null_percentage == 25.0
    assert cols["amount"].mean == 20.0
    assert cols["amount"].median == 20.0

    assert cols["email"].masked is True
    assert cols["email"].min_value == MASKED_VALUE
    assert cols["email"].top_values == []


def test_schema_drift_detection_and_policies() -> None:
    baseline = SchemaSnapshot(
        dataset_name="tx",
        columns=[
            ColumnSchema(name="id", data_type="string", raw_type="object", nullable=False, position=0),
            ColumnSchema(name="amt", data_type="float", raw_type="float64", nullable=False, position=1),
            ColumnSchema(name="legacy", data_type="string", raw_type="object", nullable=True, position=2),
        ],
    )
    current = SchemaSnapshot(
        dataset_name="tx",
        columns=[
            ColumnSchema(name="id", data_type="integer", raw_type="int64", nullable=True, position=0),
            ColumnSchema(name="amt", data_type="float", raw_type="float64", nullable=False, position=1),
            ColumnSchema(name="legacy_v2", data_type="string", raw_type="object", nullable=True, position=2),
            ColumnSchema(name="extra", data_type="boolean", raw_type="bool", nullable=False, position=3),
        ],
    )
    diff = detect_schema_drift(baseline, current, policy=SchemaPolicyConfig())
    assert diff.has_drift is True
    assert diff.status == ExecutionStatus.FAILED
    change_types = {c.change_type for c in diff.changes}
    assert "TYPE_CHANGE" in change_types
    assert "NEW_COLUMN" in change_types
    assert "POSSIBLE_RENAME" in change_types
    rename = next(c for c in diff.changes if c.change_type == "POSSIBLE_RENAME")
    assert rename.inferred is True

    # Expected schema validator with IGNORE policy passes
    ignore_policy = SchemaPolicyConfig(
        on_new_column=SchemaPolicyAction.IGNORE,
        on_removed_column=SchemaPolicyAction.IGNORE,
        on_type_change=SchemaPolicyAction.IGNORE,
        on_nullable_change=SchemaPolicyAction.IGNORE,
    )
    ok_diff = validate_expected_schema(current, {"id": "string"}, policy=ignore_policy)
    assert ok_diff.has_drift is False
    assert ok_diff.status == ExecutionStatus.PASSED


def test_anomaly_thresholds_and_detector() -> None:
    assert check_z_score("rows", 500.0, [100.0, 102.0, 98.0, 101.0, 99.0], threshold=3.0) is not None
    assert check_z_score("rows", 100.5, [100.0, 102.0, 98.0, 101.0, 99.0], threshold=3.0) is None
    assert check_iqr("rows", 500.0, [10.0, 11.0, 12.0, 13.0, 14.0], multiplier=1.5) is not None
    assert check_percentage_deviation("rows", 150.0, 100.0, threshold=0.25) is not None
    assert check_moving_average("rows", 200.0, [100.0, 102.0, 98.0], pct_threshold=0.25) is not None

    def _make_profile(rows: int, null_pct: float, mean_amt: float) -> ProfileResult:
        return ProfileResult(
            dataset_name="tx",
            row_count=rows,
            column_count=1,
            columns=[
                ColumnProfile(
                    name="amount",
                    data_type="float",
                    raw_type="float64",
                    row_count=rows,
                    null_count=int(rows * null_pct / 100),
                    null_percentage=null_pct,
                    distinct_count=rows,
                    duplicate_count=0,
                    mean=mean_amt,
                )
            ],
        )

    history = [_make_profile(1000, 1.0, 50.0), _make_profile(1010, 1.1, 51.0), _make_profile(995, 0.9, 49.5)]
    current = _make_profile(2500, 35.0, 500.0)
    detector = AnomalyDetector(AnomalyConfig(min_history_points=3))
    findings = detector.detect_from_history(current, history)
    metric_names = {f.metric_name for f in findings}
    assert {"row_count", "null_percentage", "column_mean"}.issubset(metric_names)

    outlier_df = pd.DataFrame({"amount": [10, 11, 12, 13, 14, 15, 9999]})
    outliers = detector.detect_numeric_outliers(outlier_df)
    assert len(outliers) == 1
    assert outliers[0].column == "amount"


def test_quality_scoring_renormalizes_missing_dimensions() -> None:
    rules = [
        RuleResult(
            rule_id="R1",
            rule_name="nn",
            rule_type=RuleType.NOT_NULL,
            dimension=QualityDimension.COMPLETENESS,
            status=RuleStatus.PASSED,
            total_records=10,
            passed_records=10,
            failed_records=0,
        ),
        RuleResult(
            rule_id="R2",
            rule_name="min",
            rule_type=RuleType.MIN_VALUE,
            dimension=QualityDimension.VALIDITY,
            status=RuleStatus.FAILED,
            total_records=10,
            passed_records=8,
            failed_records=2,
        ),
    ]
    score = compute_quality_score(rules, config=ScoringConfig())
    # Completeness (weight 0.25) = 100, Validity (weight 0.25) = 80 -> equal effective weight 0.5 each -> 90.0
    assert score.overall_score == 90.0
    assert QualityDimension.TIMELINESS in score.missing_dimensions
    assert score.rule_scores == {"R1": 100.0, "R2": 80.0}
