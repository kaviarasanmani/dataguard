"""Unified schema extraction and type normalization across Pandas, PySpark, and SQL."""

from __future__ import annotations

from typing import Any

import pandas as pd

from dataguard.core.models import ColumnSchema, SchemaSnapshot


def normalize_dtype(raw_type: str) -> str:
    """Normalize engine-specific dtype strings into canonical logical DataGuard types.

    Canonical types: ``integer``, ``float``, ``decimal``, ``boolean``,
    ``string``, ``datetime``, ``date``, ``binary``, ``unknown``.
    """
    t = raw_type.strip().lower()
    if any(tok in t for tok in ("bool",)):
        return "boolean"
    if any(tok in t for tok in ("decimal", "numeric")):
        return "decimal"
    if any(tok in t for tok in ("int", "long", "short", "byte", "bigint", "smallint", "tinyint")):
        return "integer"
    if any(tok in t for tok in ("float", "double", "real")):
        return "float"
    if any(tok in t for tok in ("datetime", "timestamp")):
        return "datetime"
    if t == "date" or t.startswith("date"):
        return "date"
    if any(tok in t for tok in ("str", "object", "string", "char", "text", "varchar", "category")):
        return "string"
    if any(tok in t for tok in ("binary", "bytes", "blob")):
        return "binary"
    return "unknown"


def extract_pandas_schema(df: pd.DataFrame, dataset_name: str) -> SchemaSnapshot:
    """Extract a normalized SchemaSnapshot from a Pandas DataFrame."""
    columns: list[ColumnSchema] = []
    for idx, col_name in enumerate(df.columns):
        series = df[col_name]
        raw_type = str(series.dtype)
        # Treat nullability as True if any null exists or dtype allows nulls (non-strict inference)
        has_nulls = bool(series.isna().any()) if len(df) > 0 else True
        columns.append(
            ColumnSchema(
                name=str(col_name),
                data_type=normalize_dtype(raw_type),
                raw_type=raw_type,
                nullable=has_nulls,
                position=idx,
            )
        )
    return SchemaSnapshot(
        dataset_name=dataset_name,
        columns=columns,
        row_count=len(df),
    )


def extract_spark_schema(df: Any, dataset_name: str, *, include_row_count: bool = False) -> SchemaSnapshot:
    """Extract a normalized SchemaSnapshot from a PySpark DataFrame without driver collection."""
    columns: list[ColumnSchema] = []
    for idx, field in enumerate(df.schema.fields):
        raw_type = field.dataType.simpleString()
        columns.append(
            ColumnSchema(
                name=field.name,
                data_type=normalize_dtype(raw_type),
                raw_type=raw_type,
                nullable=bool(field.nullable),
                position=idx,
            )
        )
    row_count = int(df.count()) if include_row_count else None
    return SchemaSnapshot(
        dataset_name=dataset_name,
        columns=columns,
        row_count=row_count,
    )
