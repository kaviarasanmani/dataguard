"""Schema drift detection comparing baseline and observed SchemaSnapshots."""

from __future__ import annotations

from dataguard.config import SchemaPolicyConfig
from dataguard.core.models import (
    ExecutionStatus,
    SchemaChange,
    SchemaDiff,
    SchemaPolicyAction,
    SchemaSnapshot,
)


def _resolve_overall_status(changes: list[SchemaChange]) -> ExecutionStatus:
    if any(c.action == SchemaPolicyAction.FAIL for c in changes):
        return ExecutionStatus.FAILED
    if any(c.action == SchemaPolicyAction.WARN for c in changes):
        return ExecutionStatus.WARN
    return ExecutionStatus.PASSED


def detect_schema_drift(
    baseline: SchemaSnapshot,
    current: SchemaSnapshot,
    *,
    policy: SchemaPolicyConfig | None = None,
) -> SchemaDiff:
    """Compare *baseline* and *current* schemas and classify drift under *policy*.

    Column rename inference is deliberately conservative: a POSSIBLE_RENAME is
    emitted only when a single removed column and a single added column share the
    same position and normalized data type (and is explicitly flagged ``inferred=True``).
    """
    cfg = policy or SchemaPolicyConfig()
    base_map = baseline.column_map()
    curr_map = current.column_map()

    base_names = [c.name for c in baseline.columns]
    curr_names = [c.name for c in current.columns]

    removed_names = [name for name in base_names if name not in curr_map]
    added_names = [name for name in curr_names if name not in base_map]
    common_names = [name for name in base_names if name in curr_map]

    changes: list[SchemaChange] = []

    # Conservative rename heuristic: exact same position + same normalized type (1-to-1)
    inferred_renames: dict[str, str] = {}
    if removed_names and added_names:
        for rem in removed_names:
            rem_col = base_map[rem]
            candidates = [
                add
                for add in added_names
                if curr_map[add].position == rem_col.position
                and curr_map[add].data_type == rem_col.data_type
                and add not in inferred_renames.values()
            ]
            if len(candidates) == 1:
                inferred_renames[rem] = candidates[0]

    for rem in removed_names:
        if rem in inferred_renames:
            new_name = inferred_renames[rem]
            changes.append(
                SchemaChange(
                    change_type="POSSIBLE_RENAME",
                    column=f"{rem} -> {new_name}",
                    previous_value=rem,
                    current_value=new_name,
                    action=cfg.on_removed_column,
                    inferred=True,
                    message=(
                        f"Column '{rem}' was removed and '{new_name}' appeared at position "
                        f"{base_map[rem].position} with identical type '{base_map[rem].data_type}' "
                        "(inferred possible rename)."
                    ),
                )
            )
        else:
            changes.append(
                SchemaChange(
                    change_type="REMOVED_COLUMN",
                    column=rem,
                    previous_value=base_map[rem].data_type,
                    current_value=None,
                    action=cfg.on_removed_column,
                    message=f"Column '{rem}' ({base_map[rem].data_type}) was removed.",
                )
            )

    matched_added = set(inferred_renames.values())
    for add in added_names:
        if add in matched_added:
            continue
        changes.append(
            SchemaChange(
                change_type="NEW_COLUMN",
                column=add,
                previous_value=None,
                current_value=curr_map[add].data_type,
                action=cfg.on_new_column,
                message=f"New column '{add}' ({curr_map[add].data_type}) detected.",
            )
        )

    for col_name in common_names:
        b_col = base_map[col_name]
        c_col = curr_map[col_name]

        if b_col.data_type != c_col.data_type:
            changes.append(
                SchemaChange(
                    change_type="TYPE_CHANGE",
                    column=col_name,
                    previous_value=b_col.data_type,
                    current_value=c_col.data_type,
                    action=cfg.on_type_change,
                    message=(
                        f"Column '{col_name}' type changed from "
                        f"'{b_col.data_type}' to '{c_col.data_type}'."
                    ),
                )
            )

        if b_col.nullable != c_col.nullable:
            changes.append(
                SchemaChange(
                    change_type="NULLABLE_CHANGE",
                    column=col_name,
                    previous_value=b_col.nullable,
                    current_value=c_col.nullable,
                    action=cfg.on_nullable_change,
                    message=(
                        f"Column '{col_name}' nullability changed from "
                        f"{b_col.nullable} to {c_col.nullable}."
                    ),
                )
            )

        if cfg.check_order and b_col.position != c_col.position:
            changes.append(
                SchemaChange(
                    change_type="ORDER_CHANGE",
                    column=col_name,
                    previous_value=b_col.position,
                    current_value=c_col.position,
                    action=cfg.on_order_change,
                    message=(
                        f"Column '{col_name}' moved from position "
                        f"{b_col.position} to {c_col.position}."
                    ),
                )
            )

    active_changes = [c for c in changes if c.action != SchemaPolicyAction.IGNORE]
    status = _resolve_overall_status(active_changes)
    return SchemaDiff(
        dataset_name=current.dataset_name,
        has_drift=len(active_changes) > 0,
        status=status,
        changes=changes,
        baseline_captured_at=baseline.captured_at,
        current_captured_at=current.captured_at,
    )
