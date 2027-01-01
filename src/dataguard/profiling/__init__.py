"""DataGuard dataset profiling module."""

from dataguard.profiling.profiler import profile_pandas_dataframe
from dataguard.profiling.statistics import profile_pandas_column

__all__ = ["profile_pandas_column", "profile_pandas_dataframe"]
