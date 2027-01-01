"""FastAPI application factory with standardized exception handlers."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from dataguard import __version__
from dataguard.api.routes import health_router, v1_router
from dataguard.config import ApiSecurityConfig
from dataguard.core.interfaces import MetadataStore
from dataguard.exceptions import (
    ConfigurationError,
    DataGuardError,
    IngestionError,
    ReconciliationError,
    SecurityError,
)
from dataguard.storage.repository import SqlMetadataRepository


def create_app(
    *,
    store: MetadataStore | None = None,
    db_url: str | None = None,
    security_config: ApiSecurityConfig | None = None,
) -> FastAPI:
    """Create and configure a DataGuard FastAPI application instance."""
    resolved_url = db_url or os.environ.get(
        "DATAGUARD_DB_URL", "sqlite:///./.dataguard/dataguard.db"
    )
    resolved_store = store or SqlMetadataRepository.from_url(resolved_url)
    owns_store = store is None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        resolved_store.initialize()
        yield
        if owns_store and isinstance(resolved_store, SqlMetadataRepository):
            resolved_store.close()

    app = FastAPI(
        title="DataGuard API",
        description="Open-source Data Quality Observability and Validation Platform REST API",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.store = resolved_store
    app.state.security_config = security_config or ApiSecurityConfig()

    @app.exception_handler(SecurityError)
    async def handle_security_error(_request: Request, exc: SecurityError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"error": "security_error", "detail": exc.message},
        )

    @app.exception_handler(ConfigurationError)
    async def handle_config_error(_request: Request, exc: ConfigurationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": "configuration_error", "detail": exc.message},
        )

    @app.exception_handler(IngestionError)
    async def handle_ingestion_error(_request: Request, exc: IngestionError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": "ingestion_error", "detail": exc.message},
        )

    @app.exception_handler(ReconciliationError)
    async def handle_recon_error(_request: Request, exc: ReconciliationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": "reconciliation_error", "detail": exc.message},
        )

    @app.exception_handler(DataGuardError)
    async def handle_dataguard_error(_request: Request, exc: DataGuardError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": "execution_error", "detail": exc.message},
        )

    app.include_router(health_router)
    app.include_router(v1_router)
    return app
