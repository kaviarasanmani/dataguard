"""File and DataFrame readers with explicit schema casting and chunked CSV support."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd

from dataguard.config import SourceConfig
from dataguard.exceptions import IngestionError
from dataguard.ingestion.connectors import SqlConnector

_PANDAS_DTYPE_MAP: dict[str, str] = {
    "integer": "Int64",
    "int": "Int64",
    "int64": "Int64",
    "float": "float64",
    "float64": "float64",
    "string": "string",
    "str": "string",
    "boolean": "boolean",
    "bool": "boolean",
}


def _infer_format(path: Path, configured_format: str) -> str:
    if configured_format != "auto":
        return configured_format
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        return "csv"
    if suffix in (".parquet", ".pq"):
        return "parquet"
    raise IngestionError(
        f"Unsupported or unrecognized file format for '{path}'. "
        "Supported file extensions: .csv, .tsv, .parquet (or specify format explicitly)."
    )


def _apply_explicit_schema(df: pd.DataFrame, explicit_schema: dict[str, str]) -> pd.DataFrame:
    """Validate required columns exist and coerce dtypes according to explicit_schema."""
    missing_cols = [col for col in explicit_schema if col not in df.columns]
    if missing_cols:
        raise IngestionError(
            f"Missing expected columns defined in explicit_schema: {', '.join(missing_cols)}"
        )
    result = df.copy()
    for col, target_type in explicit_schema.items():
        norm = target_type.strip().lower()
        try:
            if norm in ("datetime", "timestamp", "date"):
                result[col] = pd.to_datetime(result[col], errors="raise")
            elif norm in _PANDAS_DTYPE_MAP:
                pd_dtype = _PANDAS_DTYPE_MAP[norm]
                if pd_dtype in ("Int64", "float64"):
                    result[col] = pd.to_numeric(result[col], errors="raise").astype(pd_dtype)
                else:
                    result[col] = result[col].astype(pd_dtype)
            else:
                result[col] = result[col].astype(target_type)
        except Exception as exc:
            raise IngestionError(
                f"Failed to coerce column '{col}' to type '{target_type}': {exc}"
            ) from exc
    return result


def read_csv(
    path: str | Path,
    *,
    encoding: str = "utf-8",
    delimiter: str = ",",
    chunk_size: int | None = None,
    explicit_schema: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Read a CSV file into a Pandas DataFrame with clear error handling."""
    file_path = Path(path)
    if not file_path.exists():
        raise IngestionError(f"CSV file not found: {file_path}")
    if not file_path.is_file():
        raise IngestionError(f"CSV path is not a file: {file_path}")

    try:
        if chunk_size is not None:
            chunks = list(
                pd.read_csv(
                    file_path,
                    encoding=encoding,
                    sep=delimiter,
                    chunksize=chunk_size,
                    keep_default_na=True,
                )
            )
            df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
        else:
            df = pd.read_csv(
                file_path,
                encoding=encoding,
                sep=delimiter,
                keep_default_na=True,
            )
    except pd.errors.EmptyDataError as exc:
        raise IngestionError(f"CSV file '{file_path}' is empty or has no header row.") from exc
    except pd.errors.ParserError as exc:
        raise IngestionError(f"Failed to parse CSV file '{file_path}': {exc}") from exc
    except UnicodeDecodeError as exc:
        raise IngestionError(
            f"Encoding error reading CSV '{file_path}' with encoding '{encoding}': {exc}"
        ) from exc
    except OSError as exc:
        raise IngestionError(f"Failed to read CSV file '{file_path}': {exc}") from exc

    if explicit_schema:
        df = _apply_explicit_schema(df, explicit_schema)
    return df


def iter_csv_chunks(
    path: str | Path,
    *,
    chunk_size: int = 50_000,
    encoding: str = "utf-8",
    delimiter: str = ",",
) -> Iterator[pd.DataFrame]:
    """Stream a large CSV file in memory-bounded DataFrame chunks."""
    file_path = Path(path)
    if not file_path.exists():
        raise IngestionError(f"CSV file not found: {file_path}")
    if chunk_size <= 0:
        raise IngestionError("chunk_size must be a positive integer.")
    try:
        reader = pd.read_csv(
            file_path,
            encoding=encoding,
            sep=delimiter,
            chunksize=chunk_size,
            keep_default_na=True,
        )
        yield from reader
    except Exception as exc:
        raise IngestionError(f"Failed to stream CSV chunks from '{file_path}': {exc}") from exc


def read_parquet(
    path: str | Path,
    *,
    explicit_schema: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Read a Parquet file into a Pandas DataFrame."""
    file_path = Path(path)
    if not file_path.exists():
        raise IngestionError(f"Parquet file not found: {file_path}")
    try:
        df = pd.read_parquet(file_path)
    except ImportError as exc:
        raise IngestionError(
            "Reading Parquet files requires 'pyarrow' or 'fastparquet'. "
            "Install with: pip install 'dataguard[parquet]'"
        ) from exc
    except Exception as exc:
        raise IngestionError(f"Failed to read Parquet file '{file_path}': {exc}") from exc

    if explicit_schema:
        df = _apply_explicit_schema(df, explicit_schema)
    return df


def read_source(source: SourceConfig, *, base_dir: Path | None = None) -> pd.DataFrame:
    """Load any configured SourceConfig into a Pandas DataFrame."""
    if source.format == "sql" or source.connection_url is not None:
        assert source.connection_url is not None
        connector = SqlConnector(source.connection_url)
        try:
            if source.table:
                df = connector.read_table(source.table, chunk_size=source.chunk_size)
            elif source.query:
                df = connector.read_query(source.query, chunk_size=source.chunk_size)
            else:
                raise IngestionError("SQL source requires 'table' or 'query'.")
        finally:
            connector.dispose()
        if source.explicit_schema:
            df = _apply_explicit_schema(df, source.explicit_schema)
        return df

    assert source.path is not None
    raw_path = Path(source.path)
    resolved_path = raw_path if raw_path.is_absolute() or base_dir is None else base_dir / raw_path
    fmt = _infer_format(resolved_path, source.format)

    if fmt == "csv":
        return read_csv(
            resolved_path,
            encoding=source.encoding,
            delimiter=source.delimiter,
            chunk_size=source.chunk_size,
            explicit_schema=source.explicit_schema,
        )
    if fmt == "parquet":
        return read_parquet(resolved_path, explicit_schema=source.explicit_schema)
    raise IngestionError(f"Unsupported source format: '{fmt}'.")


def load_dataframe(data: Any) -> pd.DataFrame:
    """Accept a Pandas DataFrame, path string, Path, or SourceConfig and return a DataFrame."""
    if isinstance(data, pd.DataFrame):
        return data
    if isinstance(data, SourceConfig):
        return read_source(data)
    if isinstance(data, (str, Path)):
        return read_source(SourceConfig(path=str(data)))
    raise IngestionError(
        f"Unsupported input type '{type(data).__name__}' for Pandas loader. "
        "Expected pd.DataFrame, SourceConfig, str, or Path."
    )
