"""Statistical helpers for Pandas dataset profiling with sensitive-data masking."""

from __future__ import annotations

import pandas as pd

from dataguard.core.models import ColumnProfile
from dataguard.ingestion.schema_reader import normalize_dtype
from dataguard.validation.rules import MASKED_VALUE, to_python_scalar


def profile_pandas_column(
    series: pd.Series,
    *,
    sensitive: bool = False,
    include_top_values: bool = False,
    top_n: int = 5,
) -> ColumnProfile:
    """Compute column-level statistics tailored to numeric, date, or categorical dtypes."""
    row_count = len(series)
    null_count = int(series.isna().sum())
    null_pct = round((null_count / row_count) * 100.0, 4) if row_count > 0 else 0.0
    non_null = series.dropna()
    distinct_count = int(non_null.nunique())
    duplicate_count = max(0, len(non_null) - distinct_count)

    raw_type = str(series.dtype)
    norm_type = normalize_dtype(raw_type)

    min_val = None
    max_val = None
    mean_val: float | None = None
    median_val: float | None = None
    std_val: float | None = None
    top_values: list[dict[str, object]] = []

    if len(non_null) > 0:
        is_bool = pd.api.types.is_bool_dtype(series)
        is_num = pd.api.types.is_numeric_dtype(series) and not is_bool
        is_dt = pd.api.types.is_datetime64_any_dtype(series)

        if is_num:
            min_val = MASKED_VALUE if sensitive else to_python_scalar(non_null.min())
            max_val = MASKED_VALUE if sensitive else to_python_scalar(non_null.max())
            raw_mean = to_python_scalar(non_null.mean())
            raw_median = to_python_scalar(non_null.median())
            raw_std = to_python_scalar(non_null.std(ddof=0))
            mean_val = round(float(raw_mean), 6) if raw_mean is not None else None
            median_val = round(float(raw_median), 6) if raw_median is not None else None
            std_val = round(float(raw_std), 6) if raw_std is not None else None
        elif is_dt:
            min_val = MASKED_VALUE if sensitive else to_python_scalar(non_null.min())
            max_val = MASKED_VALUE if sensitive else to_python_scalar(non_null.max())
        else:
            # Categorical / string / boolean: avoid exposing raw values when masked
            if not sensitive:
                try:
                    min_val = to_python_scalar(non_null.astype(str).min())
                    max_val = to_python_scalar(non_null.astype(str).max())
                except Exception:
                    min_val = None
                    max_val = None
                if include_top_values:
                    vc = non_null.value_counts().head(top_n)
                    top_values = [
                        {"value": to_python_scalar(val), "count": int(cnt)}
                        for val, cnt in vc.items()
                    ]
            else:
                min_val = MASKED_VALUE
                max_val = MASKED_VALUE

    return ColumnProfile(
        name=str(series.name),
        data_type=norm_type,
        raw_type=raw_type,
        row_count=row_count,
        null_count=null_count,
        null_percentage=null_pct,
        distinct_count=distinct_count,
        duplicate_count=duplicate_count,
        min_value=min_val,
        max_value=max_val,
        mean=mean_val,
        median=median_val,
        std_dev=std_val,
        top_values=top_values,
        masked=sensitive,
    )
