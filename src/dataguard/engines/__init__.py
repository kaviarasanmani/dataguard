"""Execution engines (Pandas, PySpark) and optional ValidateX adapter."""

from dataguard.engines.base import BaseEngine
from dataguard.engines.pandas_engine import PandasEngine
from dataguard.engines.spark_engine import SparkEngine, is_pyspark_available
from dataguard.engines.validatex_adapter import (
    SUPPORTED_VALIDATEX_RULES,
    ValidateXAdapter,
    is_validatex_available,
)

__all__ = [
    "SUPPORTED_VALIDATEX_RULES",
    "BaseEngine",
    "PandasEngine",
    "SparkEngine",
    "ValidateXAdapter",
    "is_pyspark_available",
    "is_validatex_available",
]
