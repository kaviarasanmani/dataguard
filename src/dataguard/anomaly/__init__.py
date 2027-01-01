"""Statistical anomaly detection module."""

from dataguard.anomaly.detector import AnomalyDetector
from dataguard.anomaly.thresholds import (
    check_iqr,
    check_moving_average,
    check_percentage_deviation,
    check_z_score,
)

__all__ = [
    "AnomalyDetector",
    "check_iqr",
    "check_moving_average",
    "check_percentage_deviation",
    "check_z_score",
]
