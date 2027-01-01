"""Unit tests for configuration parsing, security guards, logging redaction, and ingestion."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine

from dataguard.config import SourceConfig, load_config
from dataguard.exceptions import ConfigurationError, IngestionError, SecurityError
from dataguard.ingestion.connectors import SqlConnector
from dataguard.ingestion.readers import iter_csv_chunks, load_dataframe, read_csv, read_source
from dataguard.ingestion.schema_reader import extract_pandas_schema, normalize_dtype
from dataguard.logging import configure_logging, redact_sensitive_text


def test_load_bank_transactions_config() -> None:
    cfg = load_config(Path(__file__).resolve().parents[2] / "configs" / "bank_transactions.yaml")
    assert cfg.dataset.name == "bank_transactions"
    assert cfg.dataset.primary_key == ["transaction_id"]
    assert len(cfg.validation.rules) == 4
    assert cfg.quality_gate.minimum_score == 90.0
    assert cfg.quality_gate.fail_on_critical is True


def test_load_config_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="not found"):
        load_config(tmp_path / "nonexistent.yaml")


def test_load_config_invalid_yaml(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("dataset:\n  name: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Failed to parse YAML"):
        load_config(bad)


def test_load_config_rejects_invalid_rule_and_duplicate_ids(tmp_path: Path) -> None:
    bad_rule = tmp_path / "bad_rule.yaml"
    bad_rule.write_text(
        """
dataset:
  name: test_ds
validation:
  rules:
    - id: R1
      name: bad_range
      type: VALUE_RANGE
      column: amount
      parameters:
        min: 100
        max: 10
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="greater than"):
        load_config(bad_rule)

    dup = tmp_path / "dup.yaml"
    dup.write_text(
        """
dataset:
  name: test_ds
validation:
  rules:
    - id: R1
      name: a
      type: NOT_NULL
      column: c1
    - id: R1
      name: b
      type: NOT_NULL
      column: c2
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="Duplicate rule id"):
        load_config(dup)


def test_config_rejects_inline_python_code_in_custom_rule(tmp_path: Path) -> None:
    malicious = tmp_path / "malicious.yaml"
    malicious.write_text(
        """
dataset:
  name: test_ds
validation:
  rules:
    - id: R_EVIL
      name: evil
      type: CUSTOM_PYTHON_RULE
      parameters:
        code: "__import__('os').system('echo hacked')"
""",
        encoding="utf-8",
    )
    with pytest.raises(SecurityError, match="cannot execute inline Python"):
        load_config(malicious)


def test_read_csv_and_chunked_streaming(tmp_path: Path) -> None:
    csv_path = tmp_path / "sample.csv"
    csv_path.write_text("id;amount\n1;10.5\n2;20.0\n3;30.5\n", encoding="utf-8")

    df = read_csv(
        csv_path,
        delimiter=";",
        chunk_size=2,
        explicit_schema={"id": "integer", "amount": "float"},
    )
    assert len(df) == 3
    assert normalize_dtype(str(df["id"].dtype)) == "integer"
    assert normalize_dtype(str(df["amount"].dtype)) == "float"

    chunks = list(iter_csv_chunks(csv_path, chunk_size=2, delimiter=";"))
    assert len(chunks) == 2
    assert sum(len(c) for c in chunks) == 3


def test_read_csv_errors(tmp_path: Path) -> None:
    with pytest.raises(IngestionError, match="not found"):
        read_csv(tmp_path / "missing.csv")

    empty_file = tmp_path / "empty.csv"
    empty_file.write_text("", encoding="utf-8")
    with pytest.raises(IngestionError, match="empty"):
        read_csv(empty_file)

    csv_path = tmp_path / "valid.csv"
    csv_path.write_text("a,b\n1,hello\n", encoding="utf-8")
    with pytest.raises(IngestionError, match="Missing expected columns"):
        read_csv(csv_path, explicit_schema={"missing_col": "integer"})

    with pytest.raises(IngestionError, match="Failed to coerce"):
        read_csv(csv_path, explicit_schema={"b": "integer"})


def test_load_dataframe_invalid_type() -> None:
    with pytest.raises(IngestionError, match="Unsupported input type"):
        load_dataframe(12345)


def test_sql_connector_read_and_security(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sample.db'}"
    eng = create_engine(db_url)
    pd.DataFrame({"tx_id": ["T1", "T2"], "amount": [100, 200]}).to_sql(
        "transactions", eng, index=False, if_exists="replace"
    )
    eng.dispose()

    conn = SqlConnector(db_url)
    try:
        assert "transactions" in conn.list_tables()
        df_table = conn.read_table("transactions")
        assert len(df_table) == 2

        df_query = conn.read_query(
            "SELECT tx_id, amount FROM transactions WHERE amount >= :min_amt",
            params={"min_amt": 150},
        )
        assert list(df_query["tx_id"]) == ["T2"]

        # Via read_source
        src_df = read_source(
            SourceConfig(format="sql", connection_url=db_url, table="transactions")
        )
        assert len(src_df) == 2

        # SQL injection / DDL blocked
        with pytest.raises(SecurityError):
            conn.read_table("transactions; DROP TABLE transactions")
        with pytest.raises(SecurityError):
            conn.read_query("DELETE FROM transactions")
        with pytest.raises(SecurityError):
            conn.read_query("SELECT * FROM transactions; SELECT 1")
    finally:
        conn.dispose()


def test_schema_extraction_and_logging_redaction() -> None:
    df = pd.DataFrame({"id": [1, 2], "name": ["Alice", None], "flag": [True, False]})
    snap = extract_pandas_schema(df, "users")
    assert snap.row_count == 2
    col_map = snap.column_map()
    assert col_map["id"].data_type == "integer"
    assert col_map["name"].nullable is True
    assert col_map["flag"].data_type == "boolean"

    redacted = redact_sensitive_text(
        "Connecting to postgresql://admin:supersecret@db.internal:5432/prod api_key=abc123"
    )
    assert "supersecret" not in redacted
    assert "abc123" not in redacted
    assert "***REDACTED***" in redacted

    logger = configure_logging("INFO", json_format=True)
    assert logger.name == "dataguard"
