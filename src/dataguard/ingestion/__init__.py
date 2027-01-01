"""Data ingestion readers, SQL connectors, and schema extractors."""

from dataguard.ingestion.connectors import SqlConnector
from dataguard.ingestion.readers import (
    iter_csv_chunks,
    load_dataframe,
    read_csv,
    read_parquet,
    read_source,
)
from dataguard.ingestion.schema_reader import (
    extract_pandas_schema,
    extract_spark_schema,
    normalize_dtype,
)

__all__ = [
    "SqlConnector",
    "extract_pandas_schema",
    "extract_spark_schema",
    "iter_csv_chunks",
    "load_dataframe",
    "normalize_dtype",
    "read_csv",
    "read_parquet",
    "read_source",
]
