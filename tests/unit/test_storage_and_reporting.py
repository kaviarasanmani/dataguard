"""Unit tests for SQL metadata storage, migrations, and JSON/HTML/CSV reporting."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dataguard.core.models import (
    ColumnSchema,
    ExecutionRecord,
    ExecutionStatus,
    QualityDimension,
    QualityScore,
    RuleResult,
    RuleStatus,
    RuleType,
    SchemaSnapshot,
    Severity,
)
from dataguard.exceptions import ConfigurationError, StorageError
from dataguard.reporting.generator import ReportGenerator
from dataguard.storage.database import DatabaseManager
from dataguard.storage.repository import SqlMetadataRepository


def _sample_record(exec_id: str, dataset: str = "bank_transactions", score: float = 92.5) -> ExecutionRecord:
    return ExecutionRecord(
        execution_id=exec_id,
        dataset_name=dataset,
        engine="pandas",
        status=ExecutionStatus.FAILED if score < 90 else ExecutionStatus.PASSED,
        quality_gate_passed=score >= 90,
        quality_gate_reasons=[] if score >= 90 else ["Score below threshold"],
        quality_score=QualityScore(overall_score=score),
        total_rules=1,
        passed_rules=1 if score >= 90 else 0,
        failed_rules=0 if score >= 90 else 1,
        rule_results=[
            RuleResult(
                rule_id="RULE001",
                rule_name="tx_unique",
                rule_type=RuleType.UNIQUE,
                column="transaction_id",
                severity=Severity.CRITICAL,
                dimension=QualityDimension.UNIQUENESS,
                status=RuleStatus.PASSED if score >= 90 else RuleStatus.FAILED,
                total_records=10,
                passed_records=10 if score >= 90 else 8,
                failed_records=0 if score >= 90 else 2,
                failure_percentage=0.0 if score >= 90 else 20.0,
            )
        ],
    )


def test_migrations_idempotent_and_repository_roundtrip(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sub' / 'dg.db'}"
    db = DatabaseManager(db_url)
    first = db.run_migrations()
    second = db.run_migrations()
    assert first == [1]
    assert second == []

    repo = SqlMetadataRepository(db)
    rec1 = _sample_record("exec_001", score=80.0)
    rec2 = _sample_record("exec_002", score=95.0)
    repo.save_execution(rec1)
    repo.save_execution(rec2)

    loaded = repo.get_execution("exec_001")
    assert loaded is not None
    assert loaded.execution_id == "exec_001"
    assert loaded.quality_score is not None
    assert loaded.quality_score.overall_score == 80.0
    assert repo.get_execution("nonexistent") is None

    listed = repo.list_executions(dataset_name="bank_transactions", limit=10)
    assert len(listed) == 2
    assert repo.list_datasets() == ["bank_transactions"]

    snap = SchemaSnapshot(
        dataset_name="bank_transactions",
        columns=[ColumnSchema(name="id", data_type="string", raw_type="object", nullable=False, position=0)],
        row_count=5,
    )
    repo.save_schema_snapshot(snap)
    latest_snap = repo.get_latest_schema_snapshot("bank_transactions")
    assert latest_snap is not None
    assert latest_snap.columns[0].name == "id"
    repo.close()


def test_storage_invalid_url_raises_storage_error() -> None:
    with pytest.raises(StorageError):
        DatabaseManager("invalid_dialect_xyz://not-a-db")


def test_report_generation_json_html_csv_and_xss_escape(tmp_path: Path) -> None:
    rec1 = _sample_record("exec_r1", dataset="<script>alert(1)</script>", score=75.0)
    rec2 = _sample_record("exec_r2", dataset="<script>alert(1)</script>", score=96.0)
    gen = ReportGenerator()

    written = gen.generate(rec2, tmp_path / "out", formats=("json", "html", "csv"), history=[rec2, rec1])
    assert set(written.keys()) == {"json", "html", "csv"}

    json_payload = json.loads(written["json"].read_text(encoding="utf-8"))
    assert json_payload["execution_id"] == "exec_r2"
    assert len(json_payload["quality_trend"]) == 2

    html_content = written["html"].read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html_content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_content
    assert "<polyline" in html_content  # Historical trend SVG rendered

    csv_content = written["csv"].read_text(encoding="utf-8")
    assert "RULE001" in csv_content
    assert "execution_id,dataset_name" in csv_content

    with pytest.raises(ConfigurationError, match="Unsupported report format"):
        gen.get_writer("xml")
