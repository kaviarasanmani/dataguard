"""Aggregate metric reconciliation for numeric columns."""

from __future__ import annotations

import pandas as pd

from dataguard.core.models import AggregateComparison
from dataguard.validation.rules import to_python_scalar


def compare_aggregates_pandas(
    source_df: pd.DataFrame,
    target_df: pd.DataFrame,
    *,
    columns: list[str] | None = None,
    numeric_tolerance: float = 0.0,
) -> list[AggregateComparison]:
    """Compare sum, min, max, mean, and non-null counts across common numeric columns."""
    common_cols = [c for c in source_df.columns if c in target_df.columns]
    if columns is not None:
        target_cols = [c for c in columns if c in common_cols]
    else:
        target_cols = [
            c
            for c in common_cols
            if pd.api.types.is_numeric_dtype(source_df[c])
            and pd.api.types.is_numeric_dtype(target_df[c])
            and not pd.api.types.is_bool_dtype(source_df[c])
        ]

    comparisons: list[AggregateComparison] = []
    for col in target_cols:
        s_num = pd.to_numeric(source_df[col], errors="coerce").dropna()
        t_num = pd.to_numeric(target_df[col], errors="coerce").dropna()

        metrics: list[tuple[str, float | None, float | None]] = [
            ("non_null_count", float(len(s_num)), float(len(t_num))),
            (
                "sum",
                to_python_scalar(s_num.sum()) if len(s_num) > 0 else None,
                to_python_scalar(t_num.sum()) if len(t_num) > 0 else None,
            ),
            (
                "min",
                to_python_scalar(s_num.min()) if len(s_num) > 0 else None,
                to_python_scalar(t_num.min()) if len(t_num) > 0 else None,
            ),
            (
                "max",
                to_python_scalar(s_num.max()) if len(s_num) > 0 else None,
                to_python_scalar(t_num.max()) if len(t_num) > 0 else None,
            ),
            (
                "mean",
                to_python_scalar(s_num.mean()) if len(s_num) > 0 else None,
                to_python_scalar(t_num.mean()) if len(t_num) > 0 else None,
            ),
        ]

        for metric_name, s_val, t_val in metrics:
            s_float = float(s_val) if s_val is not None else None
            t_float = float(t_val) if t_val is not None else None
            if s_float is None and t_float is None:
                diff = 0.0
                ok = True
            elif s_float is None or t_float is None:
                diff = None
                ok = False
            else:
                diff = round(t_float - s_float, 8)
                ok = abs(t_float - s_float) <= numeric_tolerance

            comparisons.append(
                AggregateComparison(
                    column=col,
                    metric=metric_name,
                    source_value=s_float,
                    target_value=t_float,
                    difference=diff,
                    within_tolerance=ok,
                )
            )
    return comparisons
