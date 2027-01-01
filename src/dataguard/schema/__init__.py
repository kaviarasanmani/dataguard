"""Schema validation and drift detection module."""

from dataguard.schema.drift_detector import detect_schema_drift
from dataguard.schema.validator import validate_expected_schema

__all__ = ["detect_schema_drift", "validate_expected_schema"]
