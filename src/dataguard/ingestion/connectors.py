"""Safe SQLAlchemy database connector for reading tables and parameterized queries."""

from __future__ import annotations

import re
from typing import Any

import pandas as pd
from sqlalchemy import MetaData, Table, create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from dataguard.exceptions import IngestionError, SecurityError

# Strict allowlist for SQL table identifiers (optional schema.table)
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
_DISALLOWED_SQL_KEYWORDS = re.compile(
    r"\b(DROP|DELETE|TRUNCATE|INSERT|UPDATE|ALTER|CREATE|GRANT|REVOKE|EXEC|EXECUTE)\b",
    re.IGNORECASE,
)


def validate_sql_identifier(identifier: str) -> tuple[str | None, str]:
    """Validate a SQL table name (optionally schema-qualified) against injection."""
    cleaned = identifier.strip()
    if not _IDENTIFIER_RE.match(cleaned):
        raise SecurityError(
            f"Invalid SQL table identifier '{identifier}'. "
            "Only alphanumeric characters, underscores, and an optional schema prefix are permitted."
        )
    if "." in cleaned:
        schema_name, table_name = cleaned.split(".", 1)
        return schema_name, table_name
    return None, cleaned


def validate_read_only_query(query: str) -> str:
    """Ensure a SQL query is a single read-only SELECT statement."""
    cleaned = query.strip().rstrip(";").strip()
    if not cleaned:
        raise IngestionError("SQL query must not be empty.")
    if ";" in cleaned:
        raise SecurityError("Multiple SQL statements are not permitted in a single query.")
    if not cleaned.upper().startswith(("SELECT ", "WITH ")):
        raise SecurityError("Only read-only SELECT / WITH queries are permitted.")
    if _DISALLOWED_SQL_KEYWORDS.search(cleaned):
        raise SecurityError("Disallowed DDL/DML keyword detected in read-only SQL query.")
    return cleaned


class SqlConnector:
    """SQLAlchemy-backed read connector supporting SQLite, PostgreSQL, and other dialects."""

    def __init__(self, connection_url: str, *, echo: bool = False) -> None:
        if not connection_url or not connection_url.strip():
            raise IngestionError("SQL connection_url must be a non-empty string.")
        self.connection_url = connection_url
        try:
            self._engine: Engine = create_engine(connection_url, echo=echo, future=True)
        except Exception as exc:
            raise IngestionError(f"Failed to create SQL engine: {exc}") from exc

    @property
    def engine(self) -> Engine:
        return self._engine

    def list_tables(self, schema: str | None = None) -> list[str]:
        """List available table names in the connected database."""
        try:
            inspector = inspect(self._engine)
            return sorted(inspector.get_table_names(schema=schema))
        except SQLAlchemyError as exc:
            raise IngestionError(f"Failed to inspect database tables: {exc}") from exc

    def read_table(
        self,
        table_name: str,
        *,
        limit: int | None = None,
        chunk_size: int | None = None,
    ) -> pd.DataFrame:
        """Load a SQL table safely using SQLAlchemy reflection and Core select."""
        schema_name, pure_table = validate_sql_identifier(table_name)
        try:
            metadata = MetaData()
            table = Table(pure_table, metadata, autoload_with=self._engine, schema=schema_name)
            stmt = select(table)
            if limit is not None:
                stmt = stmt.limit(limit)
            with self._engine.connect() as conn:
                if chunk_size:
                    chunks = list(pd.read_sql_query(stmt, conn, chunksize=chunk_size))
                    return pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
                return pd.read_sql_query(stmt, conn)
        except SecurityError:
            raise
        except Exception as exc:
            raise IngestionError(f"Failed to read SQL table '{table_name}': {exc}") from exc

    def read_query(
        self,
        query: str,
        *,
        params: dict[str, Any] | None = None,
        chunk_size: int | None = None,
    ) -> pd.DataFrame:
        """Execute a validated read-only parameterized SQL query."""
        safe_query = validate_read_only_query(query)
        try:
            with self._engine.connect() as conn:
                if chunk_size:
                    chunks = list(
                        pd.read_sql_query(
                            text(safe_query), conn, params=params, chunksize=chunk_size
                        )
                    )
                    return pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
                return pd.read_sql_query(text(safe_query), conn, params=params)
        except SecurityError:
            raise
        except Exception as exc:
            raise IngestionError(f"Failed to execute SQL query: {exc}") from exc

    def dispose(self) -> None:
        self._engine.dispose()
