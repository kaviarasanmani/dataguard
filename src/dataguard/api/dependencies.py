"""FastAPI dependency injection, API key authentication, and safe path resolution."""

from __future__ import annotations

import hmac
from pathlib import Path

from fastapi import Depends, Header, HTTPException, Request, status

from dataguard.config import ApiSecurityConfig
from dataguard.core.execution import ExecutionManager
from dataguard.core.interfaces import MetadataStore
from dataguard.exceptions import SecurityError


def get_store(request: Request) -> MetadataStore:
    store: MetadataStore = request.app.state.store
    return store


def get_security_config(request: Request) -> ApiSecurityConfig:
    cfg: ApiSecurityConfig = request.app.state.security_config
    return cfg


def get_execution_manager(store: MetadataStore = Depends(get_store)) -> ExecutionManager:
    return ExecutionManager(store=store)


def verify_api_key(
    security: ApiSecurityConfig = Depends(get_security_config),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """Enforce constant-time API key validation when authentication is enabled."""
    if not security.require_auth and not security.api_key:
        return
    if not security.api_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="API authentication is required but DATAGUARD_API_KEY is not configured.",
        )
    if not x_api_key or not hmac.compare_digest(x_api_key, security.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


def resolve_safe_path(raw_path: str, allowed_dirs: list[str]) -> Path:
    """Resolve *raw_path* and guarantee it sits within one of *allowed_dirs*.

    Prevents arbitrary filesystem reads and directory traversal attacks via the REST API.
    """
    if not raw_path or "\x00" in raw_path:
        raise SecurityError("Invalid file path supplied to API.")

    candidate = Path(raw_path).resolve()
    resolved_roots = [Path(d).resolve() for d in allowed_dirs]
    for root in resolved_roots:
        try:
            candidate.relative_to(root)
            if not candidate.exists() or not candidate.is_file():
                raise SecurityError(f"Requested file does not exist inside allowed directories: {raw_path}")
            return candidate
        except ValueError:
            continue

    raise SecurityError(
        f"Access denied for path '{raw_path}'. "
        "API file access is restricted to configured allowed_data_dirs."
    )
