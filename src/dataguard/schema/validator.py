"""Explicit schema contract validator."""

from __future__ import annotations

from dataguard.config import SchemaPolicyConfig
from dataguard.core.models import ColumnSchema, SchemaDiff, SchemaSnapshot
from dataguard.ingestion.schema_reader import normalize_dtype
from dataguard.schema.drift_detector import detect_schema_drift


def validate_expected_schema(
    observed: SchemaSnapshot,
    expected_columns: dict[str, str],
    *,
    policy: SchemaPolicyConfig | None = None,
) -> SchemaDiff:
    """Validate an observed SchemaSnapshot against an explicit expected column-type map."""
    expected_snapshot = SchemaSnapshot(
        dataset_name=observed.dataset_name,
        columns=[
            ColumnSchema(
                name=col_name,
                data_type=normalize_dtype(col_type),
                raw_type=col_type,
                nullable=True,
                position=idx,
            )
            for idx, (col_name, col_type) in enumerate(expected_columns.items())
        ],
    )
    effective_policy = policy or SchemaPolicyConfig()
    # When validating against an explicit column map without explicit nullability,
    # ignore inferred nullability differences unless explicitly configured otherwise.
    return detect_schema_drift(expected_snapshot, observed, policy=effective_policy)
