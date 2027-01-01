"""End-to-end integration tests for ExecutionManager, Typer CLI, and FastAPI REST API."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from dataguard.api.app import create_app
from dataguard.cli import app as cli_app
from dataguard.config import ApiSecurityConfig
from dataguard.core.execution import ExecutionManager
from dataguard.core.models import ExecutionStatus, RuleStatus
from dataguard.exceptions import ExitCode
from dataguard.storage.repository import SqlMetadataRepository

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BANK_CONFIG = PROJECT_ROOT / "configs" / "bank_transactions.yaml"
SOURCE_CSV = PROJECT_ROOT / "datasets" / "source_transactions.csv"
TARGET_CSV = PROJECT_ROOT / "datasets" / "target_transactions.csv"


def test_end_to_end_banking_execution_workflow(memory_store: SqlMetadataRepository) -> None:
    manager = ExecutionManager(store=memory_store)
    record = manager.run_config_file(BANK_CONFIG, persist=True)

    assert record.dataset_name == "bank_transactions"
    assert record.status == ExecutionStatus.FAILED
    assert record.quality_gate_passed is False
    assert record.total_rules == 4
    assert record.passed_rules == 1
    assert record.failed_rules == 3

    by_id = {r.rule_id: r for r in record.rule_results}
    assert by_id["RULE001"].status == RuleStatus.FAILED  # Duplicate TX002
    assert by_id["RULE002"].status == RuleStatus.FAILED  # Null customer_id on TX003
    assert by_id["RULE003"].status == RuleStatus.FAILED  # Negative amount on TX004
    assert by_id["RULE004"].status == RuleStatus.PASSED  # Valid statuses

    assert record.reconciliation is not None
    assert record.reconciliation.is_reconciled is False
    assert record.reconciliation.missing_in_target_keys == [{"transaction_id": "TX005"}]
    assert record.reconciliation.target_duplicate_keys == [{"transaction_id": "TX002"}]

    # Persisted cleanly in store
    fetched = memory_store.get_execution(record.execution_id)
    assert fetched is not None
    assert fetched.execution_id == record.execution_id


def test_cli_validate_reconcile_profile_history_report(tmp_path: Path) -> None:
    runner = CliRunner()
    db_url = f"sqlite:///{tmp_path / 'cli_test.db'}"
    report_dir = tmp_path / "reports"

    # 1. validate banking config -> fails quality gate -> exit code 1
    res_val = runner.invoke(
        cli_app,
        [
            "validate",
            "--config",
            str(BANK_CONFIG),
            "--dataset",
            "bank_transactions",
            "--engine",
            "pandas",
            "--db-url",
            db_url,
            "--report-dir",
            str(report_dir),
            "--json",
        ],
    )
    assert res_val.exit_code == ExitCode.QUALITY_GATE_FAILED
    payload = json.loads(res_val.stdout)
    exec_id = payload["execution_id"]
    assert payload["quality_gate_passed"] is False
    assert any(report_dir.glob("*.html"))
    assert any(report_dir.glob("*.json"))

    # 2. reconcile source vs target -> mismatch -> exit code 1
    res_rec = runner.invoke(
        cli_app,
        [
            "reconcile",
            "--source",
            str(SOURCE_CSV),
            "--target",
            str(TARGET_CSV),
            "--key",
            "transaction_id",
            "--json",
        ],
    )
    assert res_rec.exit_code == ExitCode.QUALITY_GATE_FAILED
    rec_data = json.loads(res_rec.stdout)
    assert rec_data["is_reconciled"] is False
    assert rec_data["missing_in_target_count"] == 1

    # 3. reconcile source vs source -> pass -> exit code 0
    res_rec_ok = runner.invoke(
        cli_app,
        [
            "reconcile",
            "--source",
            str(SOURCE_CSV),
            "--target",
            str(SOURCE_CSV),
            "--key",
            "transaction_id",
            "--use-hash",
        ],
    )
    assert res_rec_ok.exit_code == ExitCode.SUCCESS

    # 4. profile source CSV -> exit code 0
    res_prof = runner.invoke(
        cli_app,
        ["profile", "--input", str(SOURCE_CSV), "--mask", "customer_id", "--json"],
    )
    assert res_prof.exit_code == ExitCode.SUCCESS
    prof_data = json.loads(res_prof.stdout)
    assert prof_data["row_count"] == 5

    # 5. history & report from persisted execution
    res_hist = runner.invoke(
        cli_app,
        ["history", "--dataset", "bank_transactions", "--db-url", db_url, "--json"],
    )
    assert res_hist.exit_code == ExitCode.SUCCESS
    hist_list = json.loads(res_hist.stdout)
    assert len(hist_list) == 1
    assert hist_list[0]["execution_id"] == exec_id

    out_html = tmp_path / "single_report.html"
    res_rep = runner.invoke(
        cli_app,
        [
            "report",
            "--execution-id",
            exec_id,
            "--format",
            "html",
            "--output",
            str(out_html),
            "--db-url",
            db_url,
        ],
    )
    assert res_rep.exit_code == ExitCode.SUCCESS
    assert out_html.exists()

    # 6. invalid config -> exit code 2
    res_bad = runner.invoke(
        cli_app,
        ["validate", "--config", str(tmp_path / "missing.yaml")],
    )
    assert res_bad.exit_code == ExitCode.INVALID_INPUT


def test_rest_api_endpoints_auth_and_path_sandbox(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'api_test.db'}"
    security = ApiSecurityConfig(
        api_key="test-secret-key",
        require_auth=True,
        allowed_data_dirs=[str(PROJECT_ROOT / "datasets")],
    )
    api = create_app(db_url=db_url, security_config=security)

    with TestClient(api) as client:
        # /health is unauthenticated
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        # Protected endpoint without key -> 401
        unauth = client.get("/api/v1/datasets")
        assert unauth.status_code == 401

        headers = {"X-API-Key": "test-secret-key"}

        # POST /api/v1/validate with inline records
        val_resp = client.post(
            "/api/v1/validate",
            headers=headers,
            json={
                "dataset_name": "api_transactions",
                "primary_key": ["transaction_id"],
                "records": [
                    {"transaction_id": "TX1", "amount": 100},
                    {"transaction_id": "TX2", "amount": -50},
                ],
                "rules": [
                    {
                        "id": "R1",
                        "name": "positive_amount",
                        "type": "MIN_VALUE",
                        "column": "amount",
                        "parameters": {"min": 0},
                        "severity": "HIGH",
                    }
                ],
                "minimum_score": 90.0,
            },
        )
        assert val_resp.status_code == 200
        exec_id = val_resp.json()["execution_id"]
        assert val_resp.json()["quality_gate_passed"] is False

        # GET /api/v1/datasets
        ds_resp = client.get("/api/v1/datasets", headers=headers)
        assert ds_resp.status_code == 200
        assert "api_transactions" in ds_resp.json()["datasets"]

        # GET /api/v1/executions & pagination
        list_resp = client.get("/api/v1/executions?limit=5&offset=0", headers=headers)
        assert list_resp.status_code == 200
        assert list_resp.json()["count"] == 1

        # GET /api/v1/executions/{id} & reports
        get_resp = client.get(f"/api/v1/executions/{exec_id}", headers=headers)
        assert get_resp.status_code == 200

        html_rep = client.get(f"/api/v1/executions/{exec_id}/report?format=html", headers=headers)
        assert html_rep.status_code == 200
        assert "DataGuard Quality Report" in html_rep.text

        csv_rep = client.get(f"/api/v1/executions/{exec_id}/report?format=csv", headers=headers)
        assert csv_rep.status_code == 200
        assert "positive_amount" in csv_rep.text

        # GET /api/v1/quality/{dataset_name}
        qual_resp = client.get("/api/v1/quality/api_transactions", headers=headers)
        assert qual_resp.status_code == 200
        assert qual_resp.json()["latest_execution_id"] == exec_id

        # POST /api/v1/reconcile using allowed file paths
        rec_resp = client.post(
            "/api/v1/reconcile",
            headers=headers,
            json={
                "dataset_name": "bank_transactions",
                "primary_key": ["transaction_id"],
                "source_path": str(SOURCE_CSV),
                "target_path": str(TARGET_CSV),
            },
        )
        assert rec_resp.status_code == 200
        assert rec_resp.json()["reconciliation"]["is_reconciled"] is False

        # POST /api/v1/profile
        prof_resp = client.post(
            "/api/v1/profile",
            headers=headers,
            json={"dataset_name": "bank_source", "file_path": str(SOURCE_CSV)},
        )
        assert prof_resp.status_code == 200
        assert prof_resp.json()["profile"]["row_count"] == 5

        # Path traversal attempt -> 403 Forbidden
        traversal_resp = client.post(
            "/api/v1/profile",
            headers=headers,
            json={"dataset_name": "escape", "file_path": str(PROJECT_ROOT / "pyproject.toml")},
        )
        assert traversal_resp.status_code == 403

        # 404 for unknown execution
        not_found = client.get("/api/v1/executions/exec_unknown", headers=headers)
        assert not_found.status_code == 404
