"""Dataset profiler computing dataset-level and column-level summaries."""

from __future__ import annotations

import time
from collections import Counter

import pandas as pd

from dataguard.core.models import ColumnProfile, ProfileResult
from dataguard.profiling.statistics import profile_pandas_column


def profile_pandas_dataframe(
    df: pd.DataFrame,
    *,
    dataset_name: str,
    sensitive_columns: set[str] | None = None,
    include_top_values: bool = False,
) -> ProfileResult:
    """Profile a Pandas DataFrame safely without leaking sensitive raw data."""
    started = time.perf_counter()
    sensitive = sensitive_columns or set()
    row_count = len(df)
    col_count = len(df.columns)
    duplicate_rows = int(df.duplicated().sum()) if row_count > 0 and col_count > 0 else 0

    col_profiles: list[ColumnProfile] = []
    type_counter: Counter[str] = Counter()

    for col in df.columns:
        col_str = str(col)
        prof = profile_pandas_column(
            df[col],
            sensitive=(col_str in sensitive),
            include_top_values=include_top_values,
        )
        col_profiles.append(prof)
        type_counter[prof.data_type] += 1

    duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
    return ProfileResult(
        dataset_name=dataset_name,
        row_count=row_count,
        column_count=col_count,
        duplicate_row_count=duplicate_rows,
        data_type_distribution=dict(type_counter),
        columns=col_profiles,
        duration_ms=duration_ms,
    )
