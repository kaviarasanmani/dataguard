"""Versioned FastAPI route handlers delegating business logic to ExecutionManager."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse, PlainTextResponse

from dataguard import __version__
from dataguard.api.dependencies import (
    get_execution_manager,
    get_security_config,
    get_store,
    resolve_safe_path,
    verify_api_key,
)
from dataguard.api.schemas import (
    DatasetQualityResponse,
    DatasetsResponse,
    HealthResponse,
    PaginatedExecutionsResponse,
    ProfileRequest,
    ProfileResponse,
    ReconcileRequest,
    ReconcileResponse,
    ValidateRequest,
)
from dataguard.config import ApiSecurityConfig, SourceConfig
from dataguard.core.execution import ExecutionManager
from dataguard.core.interfaces import MetadataStore
from dataguard.core.models import ExecutionRecord
from dataguard.engines.spark_engine import is_pyspark_available
from dataguard.engines.validatex_adapter import is_validatex_available
from dataguard.exceptions import ConfigurationError
from dataguard.ingestion.readers import read_source
from dataguard.monitoring.history import HistoryMonitor
from dataguard.reporting.generator import ReportGenerator
from dataguard.reporting.json_report import JsonReportWriter

health_router = APIRouter(tags=["health"])
v1_router = APIRouter(prefix="/api/v1", tags=["v1"], dependencies=[Depends(verify_api_key)])


def _load_api_dataframe(
    *,
    records: list[dict[str, object]] | None,
    file_path: str | None,
    security: ApiSecurityConfig,
    label: str = "input",
) -> pd.DataFrame:
    if records is not None:
        return pd.DataFrame(records)
    if file_path is not None:
        safe = resolve_safe_path(file_path, security.allowed_data_dirs)
        return read_source(SourceConfig(path=str(safe)))
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"Provide either inline '{label}_records' or a permitted '{label}_path'.",
    )


@health_router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    engines = ["pandas"]
    if is_pyspark_available():
        engines.append("spark")
    return HealthResponse(
        status="ok",
        version=__version__,
        engines=engines,
        validatex_available=is_validatex_available(),
    )


@v1_router.get("/datasets", response_model=DatasetsResponse)
def list_datasets(store: MetadataStore = Depends(get_store)) -> DatasetsResponse:
    datasets = store.list_datasets()
    return DatasetsResponse(datasets=datasets, total=len(datasets))


@v1_router.post("/validate", response_model=ExecutionRecord)
def validate_dataset(
    payload: ValidateRequest,
    manager: ExecutionManager = Depends(get_execution_manager),
    security: ApiSecurityConfig = Depends(get_security_config),
) -> ExecutionRecord:
    if payload.engine != "pandas":
        raise ConfigurationError(
            "REST API /api/v1/validate currently executes inline and sandboxed file payloads "
            "using the 'pandas' engine only. Use the CLI or Python SDK for PySpark DataFrames."
        )
    df = _load_api_dataframe(
        records=payload.records,
        file_path=payload.file_path,
        security=security,
        label="input",
    )
    return manager.validate_dataframe(
        df,
        dataset_name=payload.dataset_name,
        rules=payload.rules,
        primary_key=payload.primary_key,
        engine_type=payload.engine,
        use_validatex=payload.use_validatex,
        minimum_score=payload.minimum_score,
        fail_on_critical=payload.fail_on_critical,
        sensitive_columns=payload.sensitive_columns,
        persist=payload.persist,
    )


@v1_router.post("/reconcile", response_model=ReconcileResponse)
def reconcile_datasets(
    payload: ReconcileRequest,
    manager: ExecutionManager = Depends(get_execution_manager),
    security: ApiSecurityConfig = Depends(get_security_config),
) -> ReconcileResponse:
    source_df = _load_api_dataframe(
        records=payload.source_records,
        file_path=payload.source_path,
        security=security,
        label="source",
    )
    target_df = _load_api_dataframe(
        records=payload.target_records,
        file_path=payload.target_path,
        security=security,
        label="target",
    )
    result = manager.reconcile_datasets(
        source_df,
        target_df,
        dataset_name=payload.dataset_name,
        primary_key=payload.primary_key,
        numeric_tolerance=payload.numeric_tolerance,
        decimal_precision=payload.decimal_precision,
        compare_columns=payload.compare_columns,
        compare_aggregates=payload.compare_aggregates,
        use_row_hash=payload.use_row_hash,
        sensitive_columns=set(payload.sensitive_columns),
    )
    return ReconcileResponse(reconciliation=result)


@v1_router.post("/profile", response_model=ProfileResponse)
def profile_dataset(
    payload: ProfileRequest,
    manager: ExecutionManager = Depends(get_execution_manager),
    security: ApiSecurityConfig = Depends(get_security_config),
) -> ProfileResponse:
    df = _load_api_dataframe(
        records=payload.records,
        file_path=payload.file_path,
        security=security,
        label="input",
    )
    profile = manager.profile_dataset(
        df,
        dataset_name=payload.dataset_name,
        sensitive_columns=set(payload.sensitive_columns),
    )
    return ProfileResponse(profile=profile)


@v1_router.get("/executions", response_model=PaginatedExecutionsResponse)
def list_executions(
    dataset_name: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    store: MetadataStore = Depends(get_store),
) -> PaginatedExecutionsResponse:
    items = store.list_executions(dataset_name=dataset_name, limit=limit, offset=offset)
    return PaginatedExecutionsResponse(
        items=items,
        limit=limit,
        offset=offset,
        count=len(items),
    )


@v1_router.get("/executions/{execution_id}", response_model=ExecutionRecord)
def get_execution(
    execution_id: str,
    store: MetadataStore = Depends(get_store),
) -> ExecutionRecord:
    record = store.get_execution(execution_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution '{execution_id}' not found.",
        )
    return record


@v1_router.get("/executions/{execution_id}/report")
def get_execution_report(
    execution_id: str,
    fmt: str = Query(default="json", alias="format"),
    store: MetadataStore = Depends(get_store),
) -> object:
    record = store.get_execution(execution_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution '{execution_id}' not found.",
        )
    history = store.list_executions(dataset_name=record.dataset_name, limit=20)
    generator = ReportGenerator()
    norm_fmt = fmt.strip().lower()
    if norm_fmt == "html":
        return HTMLResponse(content=generator.render(record, fmt="html", history=history))
    if norm_fmt == "csv":
        return PlainTextResponse(
            content=generator.render(record, fmt="csv"),
            media_type="text/csv",
        )
    if norm_fmt == "json":
        return JsonReportWriter().build_payload(record, history=history)
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported report format '{fmt}'. Expected json, html, or csv.",
    )


@v1_router.get("/quality/{dataset_name}", response_model=DatasetQualityResponse)
def get_dataset_quality(
    dataset_name: str,
    limit: int = Query(default=20, ge=1, le=200),
    store: MetadataStore = Depends(get_store),
) -> DatasetQualityResponse:
    monitor = HistoryMonitor(store)
    history = monitor.get_dataset_history(dataset_name, limit=limit)
    if not history:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No execution history found for dataset '{dataset_name}'.",
        )
    latest = history[0]
    return DatasetQualityResponse(
        dataset_name=dataset_name,
        latest_execution_id=latest.execution_id,
        latest_score=latest.quality_score.overall_score if latest.quality_score else None,
        latest_status=latest.status.value,
        trend=monitor.get_quality_trend(dataset_name, limit=limit),
    )
