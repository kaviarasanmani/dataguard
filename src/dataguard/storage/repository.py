"""SQLAlchemy repository implementing MetadataStore for SQLite and PostgreSQL."""

from __future__ import annotations

from typing import cast

from sqlalchemy import desc, select
from sqlalchemy.exc import SQLAlchemyError

from dataguard.core.interfaces import MetadataStore
from dataguard.core.models import ExecutionRecord, SchemaSnapshot
from dataguard.exceptions import StorageError
from dataguard.storage.database import DatabaseManager
from dataguard.storage.models import ExecutionORM, RuleResultORM, SchemaSnapshotORM


class SqlMetadataRepository(MetadataStore):
    """Persistent execution history and schema snapshot repository."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self.db = db_manager

    @classmethod
    def from_url(cls, url: str, *, echo: bool = False) -> SqlMetadataRepository:
        repo = cls(DatabaseManager(url, echo=echo))
        repo.initialize()
        return repo

    def initialize(self) -> None:
        self.db.run_migrations()

    def save_execution(self, record: ExecutionRecord) -> None:
        try:
            with self.db.session() as sess:
                exec_row = ExecutionORM(
                    execution_id=record.execution_id,
                    dataset_name=record.dataset_name,
                    engine=record.engine,
                    started_at=record.started_at,
                    ended_at=record.ended_at,
                    duration_ms=record.duration_ms,
                    status=record.status.value,
                    quality_gate_passed=1 if record.quality_gate_passed else 0,
                    quality_score=(
                        record.quality_score.overall_score if record.quality_score else None
                    ),
                    total_rules=record.total_rules,
                    passed_rules=record.passed_rules,
                    failed_rules=record.failed_rules,
                    error_summary=record.error_summary,
                    payload_json=record.model_dump_json(),
                )
                for rr in record.rule_results:
                    exec_row.rule_results.append(
                        RuleResultORM(
                            rule_id=rr.rule_id,
                            rule_name=rr.rule_name,
                            rule_type=rr.rule_type.value,
                            column_name=rr.column,
                            severity=rr.severity.value,
                            dimension=rr.dimension.value,
                            status=rr.status.value,
                            total_records=rr.total_records,
                            passed_records=rr.passed_records,
                            failed_records=rr.failed_records,
                            failure_percentage=rr.failure_percentage,
                            duration_ms=rr.duration_ms,
                            error_details=rr.error_details,
                        )
                    )
                sess.merge(exec_row)
                sess.commit()
        except SQLAlchemyError as exc:
            raise StorageError(f"Failed to save execution '{record.execution_id}': {exc}") from exc

    def get_execution(self, execution_id: str) -> ExecutionRecord | None:
        try:
            with self.db.session() as sess:
                row = sess.get(ExecutionORM, execution_id)
                if row is None:
                    return None
                return cast(ExecutionRecord, ExecutionRecord.model_validate_json(row.payload_json))
        except SQLAlchemyError as exc:
            raise StorageError(f"Failed to fetch execution '{execution_id}': {exc}") from exc

    def list_executions(
        self,
        *,
        dataset_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ExecutionRecord]:
        try:
            with self.db.session() as sess:
                stmt = select(ExecutionORM).order_by(desc(ExecutionORM.started_at))
                if dataset_name:
                    stmt = stmt.where(ExecutionORM.dataset_name == dataset_name)
                stmt = stmt.offset(offset).limit(limit)
                rows = sess.scalars(stmt).all()
                return [ExecutionRecord.model_validate_json(r.payload_json) for r in rows]
        except SQLAlchemyError as exc:
            raise StorageError(f"Failed to list executions: {exc}") from exc

    def list_datasets(self) -> list[str]:
        try:
            with self.db.session() as sess:
                stmt = (
                    select(ExecutionORM.dataset_name)
                    .distinct()
                    .order_by(ExecutionORM.dataset_name)
                )
                return list(sess.scalars(stmt).all())
        except SQLAlchemyError as exc:
            raise StorageError(f"Failed to list datasets: {exc}") from exc

    def save_schema_snapshot(self, snapshot: SchemaSnapshot) -> None:
        try:
            with self.db.session() as sess:
                sess.add(
                    SchemaSnapshotORM(
                        dataset_name=snapshot.dataset_name,
                        captured_at=snapshot.captured_at,
                        row_count=snapshot.row_count,
                        snapshot_json=snapshot.model_dump_json(),
                    )
                )
                sess.commit()
        except SQLAlchemyError as exc:
            raise StorageError(
                f"Failed to save schema snapshot for '{snapshot.dataset_name}': {exc}"
            ) from exc

    def get_latest_schema_snapshot(self, dataset_name: str) -> SchemaSnapshot | None:
        try:
            with self.db.session() as sess:
                stmt = (
                    select(SchemaSnapshotORM)
                    .where(SchemaSnapshotORM.dataset_name == dataset_name)
                    .order_by(desc(SchemaSnapshotORM.captured_at), desc(SchemaSnapshotORM.id))
                    .limit(1)
                )
                row = sess.scalar(stmt)
                if row is None:
                    return None
                return cast(SchemaSnapshot, SchemaSnapshot.model_validate_json(row.snapshot_json))
        except SQLAlchemyError as exc:
            raise StorageError(
                f"Failed to fetch latest schema snapshot for '{dataset_name}': {exc}"
            ) from exc

    def close(self) -> None:
        self.db.dispose()
