"""Rule-based statistical anomaly detection engine."""

from __future__ import annotations

import pandas as pd

from dataguard.anomaly.thresholds import (
    check_iqr,
    check_moving_average,
    check_percentage_deviation,
    check_z_score,
)
from dataguard.config import AnomalyConfig
from dataguard.core.models import AnomalyFinding, ProfileResult, Severity


class AnomalyDetector:
    """Detects volume, null-rate, distribution, and outlier anomalies.

    Anomaly findings are advisory statistical warnings and are strictly separated
    from deterministic validation rule failures.
    """

    def __init__(self, config: AnomalyConfig | None = None) -> None:
        self.config = config or AnomalyConfig()

    def detect_from_history(
        self,
        current_profile: ProfileResult,
        historical_profiles: list[ProfileResult],
    ) -> list[AnomalyFinding]:
        """Compare current dataset profile metrics against historical profile baselines."""
        if not self.config.enabled:
            return []

        findings: list[AnomalyFinding] = []
        if len(historical_profiles) < self.config.min_history_points:
            return findings

        # 1. Sudden row-count changes (moving average + Z-score)
        row_history = [float(p.row_count) for p in historical_profiles]
        ma_finding = check_moving_average(
            "row_count",
            float(current_profile.row_count),
            row_history,
            window=self.config.moving_average_window,
            pct_threshold=self.config.pct_deviation_threshold,
        )
        if ma_finding:
            findings.append(ma_finding)

        z_finding = check_z_score(
            "row_count",
            float(current_profile.row_count),
            row_history,
            threshold=self.config.z_score_threshold,
        )
        if z_finding and not ma_finding:
            findings.append(z_finding)

        # 2. Unexpected null percentage increases and numeric distribution shifts
        for col_prof in current_profile.columns:
            col_name = col_prof.name
            hist_cols = [
                c
                for p in historical_profiles
                for c in p.columns
                if c.name == col_name
            ]
            if len(hist_cols) < self.config.min_history_points:
                continue

            null_hist = [c.null_percentage for c in hist_cols]
            avg_null = sum(null_hist) / len(null_hist)
            # Only flag null spikes (increase above baseline)
            if col_prof.null_percentage > avg_null:
                null_finding = check_z_score(
                    "null_percentage",
                    col_prof.null_percentage,
                    null_hist,
                    threshold=self.config.z_score_threshold,
                    column=col_name,
                )
                if null_finding:
                    findings.append(null_finding)
                elif (col_prof.null_percentage - avg_null) >= self.config.pct_deviation_threshold * 100.0:
                    pct_f = check_percentage_deviation(
                        "null_percentage",
                        col_prof.null_percentage,
                        avg_null,
                        threshold=self.config.pct_deviation_threshold,
                        column=col_name,
                    )
                    if pct_f:
                        findings.append(pct_f)

            # Numeric distribution shift (mean)
            if col_prof.mean is not None:
                mean_hist = [c.mean for c in hist_cols if c.mean is not None]
                if len(mean_hist) >= self.config.min_history_points:
                    mean_z = check_z_score(
                        "column_mean",
                        col_prof.mean,
                        mean_hist,
                        threshold=self.config.z_score_threshold,
                        column=col_name,
                    )
                    if mean_z:
                        findings.append(mean_z)

        return findings

    def detect_numeric_outliers(
        self,
        df: pd.DataFrame,
        *,
        columns: list[str] | None = None,
    ) -> list[AnomalyFinding]:
        """Detect within-dataset numeric outliers using IQR fences."""
        if not self.config.enabled or len(df) < 4:
            return []

        target_cols = columns or [
            str(c)
            for c in df.columns
            if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])
        ]
        findings: list[AnomalyFinding] = []
        for col in target_cols:
            if col not in df.columns:
                continue
            series = pd.to_numeric(df[col], errors="coerce").dropna()
            if len(series) < 4:
                continue
            q1 = float(series.quantile(0.25))
            q3 = float(series.quantile(0.75))
            iqr = q3 - q1
            if iqr == 0.0:
                continue
            lower = q1 - self.config.iqr_multiplier * iqr
            upper = q3 + self.config.iqr_multiplier * iqr
            outlier_mask = (series < lower) | (series > upper)
            outlier_count = int(outlier_mask.sum())
            if outlier_count > 0:
                pct = round((outlier_count / len(series)) * 100.0, 2)
                findings.append(
                    AnomalyFinding(
                        metric_name="numeric_outliers",
                        column=col,
                        method="iqr",
                        observed_value=float(outlier_count),
                        baseline_value=0.0,
                        threshold=self.config.iqr_multiplier,
                        score=pct,
                        severity=Severity.MEDIUM if pct >= 5.0 else Severity.LOW,
                        is_anomaly=True,
                        message=(
                            f"Column '{col}' has {outlier_count} ({pct}%) values outside "
                            f"IQR fences [{lower:.4g}, {upper:.4g}]."
                        ),
                    )
                )
        return findings

    def detect_single_metric_iqr(
        self,
        metric_name: str,
        observed: float,
        history: list[float],
        *,
        column: str | None = None,
    ) -> AnomalyFinding | None:
        return check_iqr(
            metric_name,
            observed,
            history,
            multiplier=self.config.iqr_multiplier,
            column=column,
        )
