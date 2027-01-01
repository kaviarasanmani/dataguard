"""Unit tests covering all 12 native validation rule types and edge cases."""

from __future__ import annotations

import pandas as pd

from dataguard.config import RuleConfig
from dataguard.core.models import RuleResult, RuleStatus, RuleType, Severity
from dataguard.core.registry import RuleRegistry
from dataguard.engines.pandas_engine import PandasEngine
from dataguard.validation.engine import ValidationEngine, register_pandas_rules
from dataguard.validation.rules import MASKED_VALUE


def _engine_and_validator(registry: RuleRegistry | None = None) -> ValidationEngine:
    reg = registry or RuleRegistry()
    register_pandas_rules(reg)
    return ValidationEngine(PandasEngine(registry=reg), registry=reg)


def test_not_null_and_not_empty() -> None:
    df = pd.DataFrame({"id": ["1", "2", "3", "4"], "name": ["Alice", None, "", "   "]})
    val = _engine_and_validator()
    rules = [
        RuleConfig(id="R1", name="not_null", type=RuleType.NOT_NULL, column="name"),
        RuleConfig(id="R2", name="not_empty", type=RuleType.NOT_EMPTY, column="name"),
    ]
    res = val.validate(df, rules, primary_key=["id"])
    assert res[0].status == RuleStatus.FAILED
    assert res[0].failed_records == 1
    assert res[0].failed_row_references[0].primary_key == {"id": "2"}

    assert res[1].status == RuleStatus.FAILED
    assert res[1].failed_records == 3


def test_unique_rule_detects_duplicates_and_ignores_nulls_by_default() -> None:
    df = pd.DataFrame({"tx_id": ["TX1", "TX2", "TX2", None, None]})
    val = _engine_and_validator()
    res = val.validate(
        df,
        [RuleConfig(id="R1", name="uniq", type=RuleType.UNIQUE, column="tx_id")],
        primary_key=["tx_id"],
    )[0]
    assert res.status == RuleStatus.FAILED
    assert res.failed_records == 2  # both TX2 rows
    assert res.metadata["distinct_duplicate_values"] == 1


def test_min_max_value_range_and_row_count() -> None:
    df = pd.DataFrame({"id": [1, 2, 3, 4], "amount": [-10, 0, 50, 150]})
    val = _engine_and_validator()
    rules = [
        RuleConfig(id="R_MIN", name="min0", type=RuleType.MIN_VALUE, column="amount", parameters={"min": 0}),
        RuleConfig(id="R_MAX", name="max100", type=RuleType.MAX_VALUE, column="amount", parameters={"max": 100}),
        RuleConfig(
            id="R_RNG",
            name="range0_100",
            type=RuleType.VALUE_RANGE,
            column="amount",
            parameters={"min": 0, "max": 100},
        ),
        RuleConfig(id="R_CNT_OK", name="cnt_ok", type=RuleType.ROW_COUNT, parameters={"exact": 4}),
        RuleConfig(id="R_CNT_BAD", name="cnt_bad", type=RuleType.ROW_COUNT, parameters={"min": 10}),
    ]
    results = {r.rule_id: r for r in val.validate(df, rules, primary_key=["id"])}
    assert results["R_MIN"].failed_records == 1
    assert results["R_MAX"].failed_records == 1
    assert results["R_RNG"].failed_records == 2
    assert results["R_CNT_OK"].status == RuleStatus.PASSED
    assert results["R_CNT_BAD"].status == RuleStatus.FAILED


def test_regex_accepted_values_and_data_type() -> None:
    df = pd.DataFrame(
        {
            "id": [1, 2, 3],
            "code": ["TX001", "TX002", "BAD"],
            "status": ["SUCCESS", "PENDING", "UNKNOWN"],
            "age_str": ["25", "30", "not_an_int"],
        }
    )
    val = _engine_and_validator()
    rules = [
        RuleConfig(
            id="R_RE", name="re", type=RuleType.REGEX, column="code", parameters={"pattern": r"^TX\d{3}$"}
        ),
        RuleConfig(
            id="R_ACC",
            name="acc",
            type=RuleType.ACCEPTED_VALUES,
            column="status",
            parameters={"values": ["SUCCESS", "PENDING", "FAILED"]},
        ),
        RuleConfig(
            id="R_DT",
            name="dt",
            type=RuleType.DATA_TYPE,
            column="age_str",
            parameters={"expected_type": "integer"},
        ),
    ]
    results = {r.rule_id: r for r in val.validate(df, rules, primary_key=["id"])}
    assert results["R_RE"].failed_records == 1
    assert results["R_ACC"].failed_records == 1
    assert results["R_DT"].failed_records == 1


def test_referential_integrity_with_reference_df_and_values() -> None:
    df = pd.DataFrame({"tx_id": ["T1", "T2", "T3"], "customer_id": ["C1", "C2", "C999"]})
    customers = pd.DataFrame({"customer_id": ["C1", "C2", "C3"]})
    val = _engine_and_validator()
    rules = [
        RuleConfig(
            id="R_FK_DF",
            name="fk_df",
            type=RuleType.REFERENTIAL_INTEGRITY,
            column="customer_id",
            parameters={"reference_source": "customers", "reference_column": "customer_id"},
        ),
        RuleConfig(
            id="R_FK_VAL",
            name="fk_val",
            type=RuleType.REFERENTIAL_INTEGRITY,
            column="customer_id",
            parameters={"reference_column": "customer_id", "reference_values": ["C1", "C2", "C999"]},
        ),
    ]
    res = val.validate(df, rules, primary_key=["tx_id"], reference_data={"customers": customers})
    assert res[0].status == RuleStatus.FAILED
    assert res[0].failed_records == 1
    assert res[0].failed_row_references[0].observed_value == "C999"
    assert res[1].status == RuleStatus.PASSED


def test_custom_python_rule_and_sensitive_masking() -> None:
    reg = RuleRegistry()
    register_pandas_rules(reg)

    def check_even_amount(data: pd.DataFrame, rule: RuleConfig) -> RuleResult:
        bad = int((data["amount"] % 2 != 0).sum())
        return RuleResult(
            rule_id=rule.id,
            rule_name=rule.name,
            rule_type=rule.type,
            severity=rule.severity,
            status=RuleStatus.PASSED if bad == 0 else RuleStatus.FAILED,
            total_records=len(data),
            passed_records=len(data) - bad,
            failed_records=bad,
            failure_percentage=round((bad / len(data)) * 100.0, 2),
        )

    reg.register_custom_rule("even_amount", check_even_amount)
    val = _engine_and_validator(reg)

    df = pd.DataFrame({"ssn": ["111-11-1111", "222-22-2222"], "amount": [10, 15]})
    rules = [
        RuleConfig(
            id="R_CUST",
            name="even",
            type=RuleType.CUSTOM_PYTHON_RULE,
            parameters={"function_name": "even_amount"},
        ),
        RuleConfig(
            id="R_MIN",
            name="min20",
            type=RuleType.MIN_VALUE,
            column="amount",
            parameters={"min": 20},
        ),
        RuleConfig(
            id="R_DISABLED",
            name="disabled",
            type=RuleType.NOT_NULL,
            column="amount",
            enabled=False,
        ),
        RuleConfig(
            id="R_MISSING_COL",
            name="missing",
            type=RuleType.NOT_NULL,
            column="does_not_exist",
            severity=Severity.CRITICAL,
        ),
    ]
    results = {
        r.rule_id: r
        for r in val.validate(df, rules, primary_key=["ssn"], sensitive_columns={"ssn", "amount"})
    }
    assert results["R_CUST"].status == RuleStatus.FAILED
    assert results["R_CUST"].failed_records == 1
    assert results["R_MIN"].failed_row_references[0].primary_key == {"ssn": MASKED_VALUE}
    assert results["R_MIN"].failed_row_references[0].observed_value == MASKED_VALUE
    assert results["R_DISABLED"].status == RuleStatus.SKIPPED
    assert results["R_MISSING_COL"].status == RuleStatus.ERROR


def test_banking_target_expected_validation_findings(target_transactions_df: pd.DataFrame) -> None:
    """Verify the supplied target_transactions.csv catches TX002 dup, TX003 null, TX004 negative."""
    val = _engine_and_validator()
    rules = [
        RuleConfig(id="RULE001", name="tx_unique", type=RuleType.UNIQUE, column="transaction_id", severity=Severity.CRITICAL),
        RuleConfig(id="RULE002", name="cust_not_null", type=RuleType.NOT_NULL, column="customer_id", severity=Severity.HIGH),
        RuleConfig(id="RULE003", name="amt_positive", type=RuleType.MIN_VALUE, column="amount", parameters={"min": 0}, severity=Severity.HIGH),
        RuleConfig(id="RULE004", name="status_valid", type=RuleType.ACCEPTED_VALUES, column="status", parameters={"values": ["SUCCESS", "PENDING", "FAILED"]}, severity=Severity.MEDIUM),
    ]
    res = {r.rule_id: r for r in val.validate(target_transactions_df, rules, primary_key=["transaction_id"])}

    assert res["RULE001"].status == RuleStatus.FAILED
    assert {ref.primary_key["transaction_id"] for ref in res["RULE001"].failed_row_references} == {"TX002"}

    assert res["RULE002"].status == RuleStatus.FAILED
    assert res["RULE002"].failed_row_references[0].primary_key == {"transaction_id": "TX003"}

    assert res["RULE003"].status == RuleStatus.FAILED
    assert res["RULE003"].failed_row_references[0].primary_key == {"transaction_id": "TX004"}
    assert res["RULE003"].failed_row_references[0].observed_value == -2000

    assert res["RULE004"].status == RuleStatus.PASSED
