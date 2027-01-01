"""Targeted unit tests for error handling, edge cases, CLI rich tables, and adapter mappings."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from dataguard.anomaly.detector import AnomalyDetector
from dataguard.anomaly.thresholds import (
    check_iqr,
    check_moving_average,
    check_percentage_deviation,
    check_z_score,
)
from dataguard.cli import app as cli_app
from dataguard.config import (
    AnomalyConfig,
    DataGuardConfig,
    DatasetConfig,
    ReconciliationConfig,
    RuleConfig,
    ScoringConfig,
    SourceConfig,
)
from dataguard.core.execution import ExecutionManager, build_engine
from dataguard.core.models import (
    QualityDimension,
    RuleStatus,
    RuleType,
)
from dataguard.core.registry import RuleRegistry
from dataguard.engines.pandas_engine import PandasEngine
from dataguard.engines.validatex_adapter import ValidateXAdapter
from dataguard.exceptions import ConfigurationError, EngineError, RuleRegistrationError
from dataguard.monitoring.metrics import compute_quality_score, compute_reconciliation_score
from dataguard.reconciliation.comparator import reconcile_pandas
from dataguard.validation.engine import ValidationEngine, register_pandas_rules

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_config_validation_edge_cases() -> None:
    with pytest.raises(ValueError, match="requires 'path'"):
        SourceConfig(format="csv")
    with pytest.raises(ValueError, match="requires either 'table' or 'query'"):
        SourceConfig(format="sql", connection_url="sqlite:///:memory:")
    with pytest.raises(ValueError, match="requires a 'column'"):
        RuleConfig(id="1", name="n", type=RuleType.NOT_NULL)
    with pytest.raises(ValueError, match="requires parameter 'min'"):
        RuleConfig(id="1", name="n", type=RuleType.MIN_VALUE, column="a")
    with pytest.raises(ValueError, match="requires parameter 'max'"):
        RuleConfig(id="1", name="n", type=RuleType.MAX_VALUE, column="a")
    with pytest.raises(ValueError, match="requires parameter 'pattern'"):
        RuleConfig(id="1", name="n", type=RuleType.REGEX, column="a")
    with pytest.raises(ValueError, match="non-empty list"):
        RuleConfig(id="1", name="n", type=RuleType.ACCEPTED_VALUES, column="a", parameters={"values": []})
    with pytest.raises(ValueError, match="requires parameter 'expected_type'"):
        RuleConfig(id="1", name="n", type=RuleType.DATA_TYPE, column="a")
    with pytest.raises(ValueError, match="requires 'reference_column'"):
        RuleConfig(id="1", name="n", type=RuleType.REFERENTIAL_INTEGRITY, column="a")
    with pytest.raises(ValueError, match="requires 'reference_source' or 'reference_values'"):
        RuleConfig(
            id="1",
            name="n",
            type=RuleType.REFERENTIAL_INTEGRITY,
            column="a",
            parameters={"reference_column": "id"},
        )
    with pytest.raises(ValueError, match="requires parameter 'function_name'"):
        RuleConfig(id="1", name="n", type=RuleType.CUSTOM_PYTHON_RULE)
    with pytest.raises(ValueError, match="requires at least one"):
        RuleConfig(id="1", name="n", type=RuleType.ROW_COUNT)
    with pytest.raises(ValueError, match="non-negative"):
        ScoringConfig(weights={QualityDimension.COMPLETENESS: -1.0})
    with pytest.raises(ValueError, match="must be positive"):
        ScoringConfig(weights={QualityDimension.COMPLETENESS: 0.0})


def test_registry_and_custom_rule_error_paths() -> None:
    reg = RuleRegistry()
    register_pandas_rules(reg)
    assert len(reg.list_supported_rules("pandas")) == 12

    with pytest.raises(RuleRegistrationError):
        reg.get_evaluator("unknown_engine", RuleType.NOT_NULL)
    with pytest.raises(RuleRegistrationError):
        reg.register_custom_rule("", lambda d, r: r)  # type: ignore[arg-type, return-value]
    with pytest.raises(RuleRegistrationError):
        reg.register_custom_rule("bad_fn", "not_callable")  # type: ignore[arg-type]

    reg.register_custom_rule("raises_err", lambda d, r: (_ for _ in ()).throw(RuntimeError("boom")))
    reg.register_custom_rule("bad_return", lambda d, r: "not_a_result")  # type: ignore[arg-type, return-value]
    assert "raises_err" in reg.list_custom_rules()

    val = ValidationEngine(PandasEngine(registry=reg), registry=reg)
    df = pd.DataFrame({"a": [1, 2]})
    r_missing = val.validate(
        df,
        [RuleConfig(id="C1", name="c1", type=RuleType.CUSTOM_PYTHON_RULE, parameters={"function_name": "nope"})],
    )[0]
    assert r_missing.status == RuleStatus.ERROR

    r_raises = val.validate(
        df,
        [RuleConfig(id="C2", name="c2", type=RuleType.CUSTOM_PYTHON_RULE, parameters={"function_name": "raises_err"})],
    )[0]
    assert r_raises.status == RuleStatus.ERROR
    assert "boom" in (r_raises.error_details or "")

    r_bad_ret = val.validate(
        df,
        [RuleConfig(id="C3", name="c3", type=RuleType.CUSTOM_PYTHON_RULE, parameters={"function_name": "bad_return"})],
    )[0]
    assert r_bad_ret.status == RuleStatus.ERROR
    reg.unregister_custom_rule("bad_return")


def test_format_range_and_ref_integrity_variants() -> None:
    val = ValidationEngine(PandasEngine())
    df = pd.DataFrame(
        {
            "id": [1, 2, 3],
            "num": [0.0, 5.0, None],
            "txt": ["hello_world", "HELLO", None],
            "flag_str": ["true", "false", "invalid"],
            "dt_str": ["2026-01-01", "2026-02-02", "not-a-date"],
            "flt_str": ["1.5", "2.5", "abc"],
        }
    )
    rules = [
        RuleConfig(id="F1", name="re_bad", type=RuleType.REGEX, column="txt", parameters={"pattern": "[unclosed"}),
        RuleConfig(id="F2", name="re_part", type=RuleType.REGEX, column="txt", parameters={"pattern": "hello", "full_match": False}),
        RuleConfig(id="F3", name="acc_ci", type=RuleType.ACCEPTED_VALUES, column="txt", parameters={"values": ["hello_world", "hello"], "case_sensitive": False, "allow_null": False}),
        RuleConfig(id="F4", name="dt_strict", type=RuleType.DATA_TYPE, column="num", parameters={"expected_type": "string", "strict_dtype": True}),
        RuleConfig(id="F5", name="dt_bool", type=RuleType.DATA_TYPE, column="flag_str", parameters={"expected_type": "boolean"}),
        RuleConfig(id="F6", name="dt_date", type=RuleType.DATA_TYPE, column="dt_str", parameters={"expected_type": "date"}),
        RuleConfig(id="F7", name="dt_float", type=RuleType.DATA_TYPE, column="flt_str", parameters={"expected_type": "float"}),
        RuleConfig(id="F8", name="min_strict", type=RuleType.MIN_VALUE, column="num", parameters={"min": 0, "strict": True, "allow_null": False}),
        RuleConfig(id="F9", name="max_strict", type=RuleType.MAX_VALUE, column="num", parameters={"max": 5, "strict": True, "allow_null": False}),
        RuleConfig(id="F10", name="rng_excl", type=RuleType.VALUE_RANGE, column="num", parameters={"min": 0, "max": 5, "inclusive": False, "allow_null": False}),
        RuleConfig(id="F11", name="fk_missing_src", type=RuleType.REFERENTIAL_INTEGRITY, column="id", parameters={"reference_source": "missing", "reference_column": "id"}),
        RuleConfig(id="F12", name="rc_max", type=RuleType.ROW_COUNT, parameters={"max": 2}),
    ]
    res = {r.rule_id: r for r in val.validate(df, rules, primary_key=["id"])}
    assert res["F1"].status == RuleStatus.ERROR
    assert res["F2"].failed_records == 1
    assert res["F3"].failed_records == 1  # null fails when allow_null=False
    assert res["F4"].status == RuleStatus.FAILED
    assert res["F5"].failed_records == 1
    assert res["F6"].failed_records == 1
    assert res["F7"].failed_records == 1
    assert res["F8"].failed_records == 2  # 0.0 and None
    assert res["F9"].failed_records == 2  # 5.0 and None
    assert res["F10"].failed_records == 3  # 0.0, 5.0, None
    assert res["F11"].status == RuleStatus.ERROR
    assert res["F12"].status == RuleStatus.FAILED


def test_validatex_adapter_all_translations() -> None:
    adapter = ValidateXAdapter(engine="pandas")
    assert adapter.translate_rule(RuleConfig(id="1", name="u", type=RuleType.UNIQUE, column="c"))[0] == "expect_column_values_to_be_unique"
    assert adapter.translate_rule(RuleConfig(id="2", name="mn", type=RuleType.MIN_VALUE, column="c", parameters={"min": 1}))[0] == "expect_column_values_to_be_between"
    assert adapter.translate_rule(RuleConfig(id="3", name="mx", type=RuleType.MAX_VALUE, column="c", parameters={"max": 5}))[0] == "expect_column_values_to_be_between"
    assert adapter.translate_rule(RuleConfig(id="4", name="re", type=RuleType.REGEX, column="c", parameters={"pattern": "^a$"}))[0] == "expect_column_values_to_match_regex"
    assert adapter.translate_rule(RuleConfig(id="5", name="ac", type=RuleType.ACCEPTED_VALUES, column="c", parameters={"values": ["A"]}))[0] == "expect_column_values_to_be_in_set"
    assert adapter.translate_rule(RuleConfig(id="6", name="dt", type=RuleType.DATA_TYPE, column="c", parameters={"expected_type": "int"}))[0] == "expect_column_values_to_be_of_type"
    assert adapter.translate_rule(RuleConfig(id="7", name="rc1", type=RuleType.ROW_COUNT, parameters={"exact": 10}))[0] == "expect_table_row_count_to_equal"
    assert adapter.translate_rule(RuleConfig(id="8", name="rc2", type=RuleType.ROW_COUNT, parameters={"min": 1, "max": 10}))[0] == "expect_table_row_count_to_be_between"
    with pytest.raises(EngineError):
        adapter.translate_rule(RuleConfig(id="9", name="ne", type=RuleType.NOT_EMPTY, column="c"))


def test_anomaly_and_scoring_edge_cases() -> None:
    assert check_z_score("m", 5.0, [5.0]) is None
    assert check_z_score("m", 5.0, [5.0, 5.0, 5.0]) is None
    assert check_z_score("m", 6.0, [5.0, 5.0, 5.0]) is not None
    assert check_iqr("m", 5.0, [1.0, 2.0]) is None
    assert check_percentage_deviation("m", 0.0, 0.0) is None
    assert check_percentage_deviation("m", 5.0, 0.0) is not None
    assert check_moving_average("m", 5.0, [5.0]) is None

    det = AnomalyDetector(AnomalyConfig(enabled=False))
    assert det.detect_numeric_outliers(pd.DataFrame({"a": [1, 2, 3, 4, 999]})) == []

    # Scoring with no rules returns 100.0
    empty_score = compute_quality_score([])
    assert empty_score.overall_score == 100.0

    # Reconciliation score on empty with null key
    bad_empty = reconcile_pandas(
        pd.DataFrame({"id": [None], "v": [1]}),
        pd.DataFrame({"id": [None], "v": [1]}),
        dataset_name="e",
        config=ReconciliationConfig(enabled=True, primary_key=["id"]),
    )
    assert compute_reconciliation_score(bad_empty) == 0.0

    with pytest.raises(EngineError):
        build_engine("unsupported_engine")


def test_cli_rich_human_output_paths(tmp_path: Path) -> None:
    runner = CliRunner()
    db_url = f"sqlite:///{tmp_path / 'rich_cli.db'}"
    cfg = PROJECT_ROOT / "configs" / "bank_transactions.yaml"
    src = PROJECT_ROOT / "datasets" / "source_transactions.csv"

    assert runner.invoke(cli_app, ["version"]).exit_code == 0
    res_v = runner.invoke(cli_app, ["validate", "--config", str(cfg), "--db-url", db_url])
    assert res_v.exit_code == 1
    assert "Validation Rules" in res_v.stdout

    res_h = runner.invoke(cli_app, ["history", "--db-url", db_url])
    assert res_h.exit_code == 0
    assert "Execution History" in res_h.stdout
    assert "67.65" in res_h.stdout

    res_p = runner.invoke(cli_app, ["profile", "--input", str(src)])
    assert res_p.exit_code == 0
    assert "Dataset Profile" in res_p.stdout

    # Missing execution ID in report -> exit code 2
    res_rep = runner.invoke(cli_app, ["report", "--execution-id", "exec_missing", "--db-url", db_url])
    assert res_rep.exit_code == 2

    # Invalid engine override -> ConfigurationError
    with pytest.raises(ConfigurationError):
        ExecutionManager().run_config_file(cfg, engine_override="duckdb")

    # Execution with no source/target -> IngestionError
    from dataguard.exceptions import IngestionError

    with pytest.raises(IngestionError):
        ExecutionManager().run_config(DataGuardConfig(dataset=DatasetConfig(name="empty")), persist=False)


def test_logging_filter_and_json_formatter_and_readers_edge_cases(tmp_path: Path) -> None:
    import json
    import logging

    from dataguard.exceptions import IngestionError
    from dataguard.ingestion.readers import read_parquet, read_source
    from dataguard.logging import JsonLogFormatter, SensitiveDataFilter

    rec = logging.LogRecord(
        name="dataguard.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Using password=%s",
        args=("topsecret123",),
        exc_info=None,
    )
    rec.execution_id = "exec_abc"
    flt = SensitiveDataFilter()
    assert flt.filter(rec) is True
    formatted = JsonLogFormatter().format(rec)
    parsed = json.loads(formatted)
    assert parsed["execution_id"] == "exec_abc"
    assert "topsecret123" not in formatted

    # Unsupported file extension & missing parquet
    bad_ext = tmp_path / "data.xyz"
    bad_ext.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(IngestionError, match="Unsupported or unrecognized"):
        read_source(SourceConfig(path=str(bad_ext)))

    with pytest.raises(IngestionError, match="not found"):
        read_parquet(tmp_path / "missing.parquet")

