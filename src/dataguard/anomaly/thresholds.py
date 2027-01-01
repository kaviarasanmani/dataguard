"""Transparent statistical anomaly threshold evaluators (Z-score, IQR, pct deviation, moving avg)."""

from __future__ import annotations

import math
from statistics import mean, pstdev

import numpy as np

from dataguard.core.models import AnomalyFinding, Severity


def check_z_score(
    metric_name: str,
    observed: float,
    history: list[float],
    *,
    threshold: float = 3.0,
    column: str | None = None,
) -> AnomalyFinding | None:
    """Flag an anomaly when |observed - mean| / std > threshold."""
    if len(history) < 2:
        return None
    mu = mean(history)
    sigma = pstdev(history)
    if sigma == 0.0:
        if math.isclose(observed, mu, rel_tol=1e-9, abs_tol=1e-12):
            return None
        z_score = float("inf")
    else:
        z_score = abs(observed - mu) / sigma

    if z_score > threshold:
        return AnomalyFinding(
            metric_name=metric_name,
            column=column,
            method="z_score",
            observed_value=round(observed, 6),
            baseline_value=round(mu, 6),
            threshold=threshold,
            score=round(z_score, 4) if math.isfinite(z_score) else 999.0,
            severity=Severity.HIGH if z_score > threshold * 1.5 else Severity.MEDIUM,
            is_anomaly=True,
            message=(
                f"Metric '{metric_name}' observed {observed:.4g} deviates from historical mean "
                f"{mu:.4g} (z-score={z_score:.2f} > {threshold})."
            ),
        )
    return None


def check_iqr(
    metric_name: str,
    observed: float,
    history: list[float],
    *,
    multiplier: float = 1.5,
    column: str | None = None,
) -> AnomalyFinding | None:
    """Flag an anomaly when observed falls outside [Q1 - k*IQR, Q3 + k*IQR]."""
    if len(history) < 4:
        return None
    arr = np.asarray(history, dtype=float)
    q1 = float(np.percentile(arr, 25))
    q3 = float(np.percentile(arr, 75))
    iqr = q3 - q1
    lower = q1 - multiplier * iqr
    upper = q3 + multiplier * iqr

    if observed < lower or observed > upper:
        baseline = float(np.median(arr))
        distance = (lower - observed) if observed < lower else (observed - upper)
        score = round(distance / iqr, 4) if iqr > 0 else round(abs(observed - baseline), 4)
        return AnomalyFinding(
            metric_name=metric_name,
            column=column,
            method="iqr",
            observed_value=round(observed, 6),
            baseline_value=round(baseline, 6),
            threshold=multiplier,
            score=score,
            severity=Severity.MEDIUM,
            is_anomaly=True,
            message=(
                f"Metric '{metric_name}' observed {observed:.4g} is outside IQR bounds "
                f"[{lower:.4g}, {upper:.4g}] (k={multiplier})."
            ),
        )
    return None


def check_percentage_deviation(
    metric_name: str,
    observed: float,
    baseline: float,
    *,
    threshold: float = 0.25,
    column: str | None = None,
) -> AnomalyFinding | None:
    """Flag an anomaly when relative change from baseline exceeds *threshold* (e.g. 0.25 = 25%)."""
    if baseline == 0.0:
        if observed == 0.0:
            return None
        pct_dev = 1.0
    else:
        pct_dev = abs(observed - baseline) / abs(baseline)

    if pct_dev > threshold:
        return AnomalyFinding(
            metric_name=metric_name,
            column=column,
            method="pct_deviation",
            observed_value=round(observed, 6),
            baseline_value=round(baseline, 6),
            threshold=threshold,
            score=round(pct_dev, 4),
            severity=Severity.HIGH if pct_dev > threshold * 2 else Severity.MEDIUM,
            is_anomaly=True,
            message=(
                f"Metric '{metric_name}' changed by {pct_dev * 100:.1f}% "
                f"(observed={observed:.4g}, baseline={baseline:.4g}, threshold={threshold * 100:.1f}%)."
            ),
        )
    return None


def check_moving_average(
    metric_name: str,
    observed: float,
    history: list[float],
    *,
    window: int = 5,
    pct_threshold: float = 0.25,
    column: str | None = None,
) -> AnomalyFinding | None:
    """Flag an anomaly when observed diverges from the trailing moving average."""
    if len(history) < 2:
        return None
    recent = history[-window:]
    ma = mean(recent)
    finding = check_percentage_deviation(
        metric_name,
        observed,
        ma,
        threshold=pct_threshold,
        column=column,
    )
    if finding is not None:
        finding.method = "moving_average"
        finding.message = (
            f"Metric '{metric_name}' observed {observed:.4g} deviates by "
            f"{finding.score * 100:.1f}% from {len(recent)}-run moving average ({ma:.4g})."
        )
    return finding
