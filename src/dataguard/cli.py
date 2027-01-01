"""Typer + Rich command-line interface for DataGuard.

Exit Code Contract:
  0 — Execution completed and quality gates passed.
  1 — Quality gate failed (or reconciliation mismatch).
  2 — Invalid configuration or user input.
  3 — Execution or infrastructure error.
"""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from dataguard import __version__
from dataguard.config import SourceConfig
from dataguard.core.execution import ExecutionManager
from dataguard.core.models import ExecutionRecord
from dataguard.exceptions import ConfigurationError, DataGuardError, ExitCode
from dataguard.ingestion.readers import read_source
from dataguard.logging import configure_logging
from dataguard.monitoring.history import HistoryMonitor
from dataguard.reporting.generator import ReportGenerator
from dataguard.storage.repository import SqlMetadataRepository

app = typer.Typer(
    name="dataguard",
    help="DataGuard — Open-source Data Quality Observability and Validation Platform.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


def _handle_exception(exc: Exception) -> None:
    if isinstance(exc, DataGuardError):
        err_console.print(f"[bold red]Error:[/bold red] {exc.message}")
        raise typer.Exit(code=exc.exit_code)
    err_console.print(f"[bold red]Unexpected error:[/bold red] {exc}")
    raise typer.Exit(code=ExitCode.EXECUTION_ERROR)


def _render_validation_summary(record: ExecutionRecord) -> None:
    score_str = f"{record.quality_score.overall_score:.2f}/100" if record.quality_score else "N/A"
    status_color = "green" if record.quality_gate_passed else "red"
    console.print(
        f"\n[bold]DataGuard Execution[/bold] [cyan]{record.execution_id}[/cyan] | "
        f"Dataset: [bold]{record.dataset_name}[/bold] | "
        f"Engine: {record.engine} | "
        f"Score: [bold]{score_str}[/bold] | "
        f"Gate: [bold {status_color}]{'PASSED' if record.quality_gate_passed else 'FAILED'}[/bold {status_color}]"
    )

    if record.rule_results:
        table = Table(title="Validation Rules", show_lines=False)
        table.add_column("Rule ID", style="cyan")
        table.add_column("Name")
        table.add_column("Type")
        table.add_column("Column")
        table.add_column("Severity")
        table.add_column("Status")
        table.add_column("Failed / Total", justify="right")
        for rr in record.rule_results:
            color = "green" if rr.status.value == "PASSED" else ("yellow" if rr.status.value == "SKIPPED" else "red")
            table.add_row(
                rr.rule_id,
                rr.rule_name,
                rr.rule_type.value,
                rr.column or "-",
                rr.severity.value,
                f"[{color}]{rr.status.value}[/{color}]",
                f"{rr.failed_records}/{rr.total_records}",
            )
        console.print(table)

    if record.reconciliation:
        rec = record.reconciliation
        r_color = "green" if rec.is_reconciled else "red"
        console.print(
            f"[bold]Reconciliation:[/bold] [{r_color}]{'MATCHED' if rec.is_reconciled else 'MISMATCH'}[/{r_color}] "
            f"(source={rec.source_row_count}, target={rec.target_row_count}, "
            f"missing={rec.missing_in_target_count}, extra={rec.extra_in_target_count}, "
            f"dup_tgt={rec.target_duplicate_key_count}, field_mismatches={rec.mismatched_row_count})"
        )

    if record.quality_gate_reasons:
        for reason in record.quality_gate_reasons:
            console.print(f"[red]  - {reason}[/red]")


@app.command()
def version() -> None:
    """Display the installed DataGuard version."""
    console.print(f"dataguard {__version__}")


@app.command()
def validate(
    config: Path = typer.Option(..., "--config", "-c", help="Path to YAML validation config."),
    dataset: str | None = typer.Option(None, "--dataset", "-d", help="Override dataset name."),
    engine: str | None = typer.Option(None, "--engine", "-e", help="Override engine (pandas|spark)."),
    db_url: str | None = typer.Option(None, "--db-url", help="Override metadata database URL."),
    report_dir: Path | None = typer.Option(None, "--report-dir", help="Write JSON & HTML reports here."),
    no_persist: bool = typer.Option(False, "--no-persist", help="Do not persist execution history."),
    json_output: bool = typer.Option(False, "--json", help="Emit machine-readable JSON to stdout."),
    log_level: str = typer.Option("WARNING", "--log-level", help="Logging verbosity."),
) -> None:
    """Validate a dataset using a YAML configuration file."""
    configure_logging(log_level)
    store: SqlMetadataRepository | None = None
    try:
        if db_url and not no_persist:
            store = SqlMetadataRepository.from_url(db_url)
        manager = ExecutionManager(store=store)
        record = manager.run_config_file(
            config,
            dataset_override=dataset,
            engine_override=engine,
            persist=not no_persist,
        )
        if report_dir is not None:
            gen = ReportGenerator()
            gen.generate(record, report_dir, formats=("json", "html"))

        if json_output:
            typer.echo(record.model_dump_json(indent=2))
        else:
            _render_validation_summary(record)

        raise typer.Exit(
            code=ExitCode.SUCCESS if record.quality_gate_passed else ExitCode.QUALITY_GATE_FAILED
        )
    except typer.Exit:
        raise
    except Exception as exc:
        _handle_exception(exc)
    finally:
        if store is not None:
            store.close()


@app.command()
def reconcile(
    source: Path = typer.Option(..., "--source", "-s", help="Path to source dataset (CSV/Parquet)."),
    target: Path = typer.Option(..., "--target", "-t", help="Path to target dataset (CSV/Parquet)."),
    key: list[str] = typer.Option(..., "--key", "-k", help="Primary key column(s). Repeat for composite keys."),
    dataset: str = typer.Option("reconciliation", "--dataset", "-d", help="Logical dataset name."),
    tolerance: float = typer.Option(0.0, "--tolerance", help="Numeric comparison tolerance."),
    decimal_precision: int | None = typer.Option(None, "--decimal-precision", help="Decimal rounding places."),
    use_hash: bool = typer.Option(False, "--use-hash", help="Enable fast row-hash pre-check."),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output."),
    log_level: str = typer.Option("WARNING", "--log-level", help="Logging verbosity."),
) -> None:
    """Reconcile source and target datasets by primary key, fields, and aggregates."""
    configure_logging(log_level)
    try:
        src_df = read_source(SourceConfig(path=str(source)))
        tgt_df = read_source(SourceConfig(path=str(target)))
        manager = ExecutionManager()
        result = manager.reconcile_datasets(
            src_df,
            tgt_df,
            dataset_name=dataset,
            primary_key=key,
            numeric_tolerance=tolerance,
            decimal_precision=decimal_precision,
            use_row_hash=use_hash,
        )

        if json_output:
            typer.echo(result.model_dump_json(indent=2))
        else:
            color = "green" if result.is_reconciled else "red"
            console.print(
                f"\n[bold]Reconciliation:[/bold] [{color}]{'MATCHED' if result.is_reconciled else 'MISMATCH'}[/{color}]"
            )
            table = Table(show_header=True)
            table.add_column("Metric")
            table.add_column("Count", justify="right")
            table.add_row("Source rows", str(result.source_row_count))
            table.add_row("Target rows", str(result.target_row_count))
            table.add_row("Matched keys", str(result.matched_key_count))
            table.add_row("Exact matched rows", str(result.exact_match_count))
            table.add_row("Missing in target", str(result.missing_in_target_count))
            table.add_row("Extra in target", str(result.extra_in_target_count))
            table.add_row("Source duplicate keys", str(result.source_duplicate_key_count))
            table.add_row("Target duplicate keys", str(result.target_duplicate_key_count))
            table.add_row("Field mismatch rows", str(result.mismatched_row_count))
            console.print(table)

        raise typer.Exit(
            code=ExitCode.SUCCESS if result.is_reconciled else ExitCode.QUALITY_GATE_FAILED
        )
    except typer.Exit:
        raise
    except Exception as exc:
        _handle_exception(exc)


@app.command()
def profile(
    input_path: Path = typer.Option(..., "--input", "-i", help="Path to CSV or Parquet file."),
    dataset: str | None = typer.Option(None, "--dataset", "-d", help="Dataset label."),
    mask: list[str] = typer.Option([], "--mask", help="Sensitive column(s) to mask."),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Profile a dataset and print column statistics."""
    try:
        df = read_source(SourceConfig(path=str(input_path)))
        manager = ExecutionManager()
        result = manager.profile_dataset(
            df,
            dataset_name=dataset or input_path.stem,
            sensitive_columns=set(mask),
        )
        if json_output:
            typer.echo(result.model_dump_json(indent=2))
        else:
            console.print(
                f"\n[bold]Dataset Profile:[/bold] {result.dataset_name} "
                f"(rows={result.row_count}, cols={result.column_count}, dup_rows={result.duplicate_row_count})"
            )
            table = Table(show_header=True)
            table.add_column("Column", style="cyan")
            table.add_column("Type")
            table.add_column("Nulls", justify="right")
            table.add_column("Null %", justify="right")
            table.add_column("Distinct", justify="right")
            table.add_column("Min")
            table.add_column("Max")
            table.add_column("Mean", justify="right")
            for col in result.columns:
                table.add_row(
                    col.name,
                    col.data_type,
                    str(col.null_count),
                    f"{col.null_percentage:.2f}%",
                    str(col.distinct_count),
                    str(col.min_value if col.min_value is not None else "-"),
                    str(col.max_value if col.max_value is not None else "-"),
                    f"{col.mean:.2f}" if col.mean is not None else "-",
                )
            console.print(table)
        raise typer.Exit(code=ExitCode.SUCCESS)
    except typer.Exit:
        raise
    except Exception as exc:
        _handle_exception(exc)


@app.command()
def report(
    execution_id: str = typer.Option(..., "--execution-id", help="Execution ID to render."),
    fmt: str = typer.Option("html", "--format", "-f", help="Report format: html, json, or csv."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Output file path."),
    db_url: str = typer.Option(
        "sqlite:///./.dataguard/dataguard.db", "--db-url", help="Metadata database URL."
    ),
) -> None:
    """Generate a JSON, HTML, or CSV report from a persisted execution."""
    store = SqlMetadataRepository.from_url(db_url)
    try:
        record = store.get_execution(execution_id)
        if record is None:
            raise ConfigurationError(f"Execution '{execution_id}' not found in metadata store.")
        history = store.list_executions(dataset_name=record.dataset_name, limit=20)
        gen = ReportGenerator()
        if output is not None:
            writer = gen.get_writer(fmt)
            written = writer.write(record, output, history=history)
            console.print(f"[green]Report written to[/green] {written}")
        else:
            typer.echo(gen.render(record, fmt=fmt, history=history))
        raise typer.Exit(code=ExitCode.SUCCESS)
    except typer.Exit:
        raise
    except Exception as exc:
        _handle_exception(exc)
    finally:
        store.close()


@app.command()
def history(
    dataset: str | None = typer.Option(None, "--dataset", "-d", help="Filter by dataset name."),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=200, help="Maximum executions to show."),
    db_url: str = typer.Option(
        "sqlite:///./.dataguard/dataguard.db", "--db-url", help="Metadata database URL."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Inspect historical validation executions and quality score trends."""
    store = SqlMetadataRepository.from_url(db_url)
    try:
        monitor = HistoryMonitor(store)
        records = (
            monitor.get_dataset_history(dataset, limit=limit)
            if dataset
            else store.list_executions(limit=limit)
        )
        if json_output:
            typer.echo(json.dumps([r.model_dump(mode="json") for r in records], indent=2))
        else:
            table = Table(title=f"Execution History ({dataset or 'all datasets'})")
            table.add_column("Execution ID", style="cyan")
            table.add_column("Dataset")
            table.add_column("Timestamp")
            table.add_column("Engine")
            table.add_column("Status")
            table.add_column("Score", justify="right")
            table.add_column("Failed/Total", justify="right")
            for rec in records:
                score = f"{rec.quality_score.overall_score:.2f}" if rec.quality_score else "-"
                table.add_row(
                    rec.execution_id,
                    rec.dataset_name,
                    rec.started_at.strftime("%Y-%m-%d %H:%M:%S"),
                    rec.engine,
                    rec.status.value,
                    score,
                    f"{rec.failed_rules}/{rec.total_rules}",
                )
            console.print(table)
        raise typer.Exit(code=ExitCode.SUCCESS)
    except typer.Exit:
        raise
    except Exception as exc:
        _handle_exception(exc)
    finally:
        store.close()


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host."),
    port: int = typer.Option(8000, "--port", help="Bind port."),
    db_url: str = typer.Option(
        "sqlite:///./.dataguard/dataguard.db", "--db-url", help="Metadata database URL."
    ),
    require_auth: bool = typer.Option(
        False, "--require-auth", help="Require X-API-Key authentication via DATAGUARD_API_KEY."
    ),
    allowed_dir: list[str] = typer.Option(
        [], "--allowed-dir", help="Permitted data directory for API file requests (repeatable)."
    ),
) -> None:
    """Start the DataGuard FastAPI REST API server."""
    try:
        import uvicorn
    except ImportError as exc:
        raise ConfigurationError(
            "Running the API server requires optional API dependencies: pip install 'dataguard[api]'"
        ) from exc

    from dataguard.api.app import create_app
    from dataguard.config import ApiSecurityConfig

    security_cfg = ApiSecurityConfig()
    if require_auth:
        security_cfg.require_auth = True
    if allowed_dir:
        security_cfg.allowed_data_dirs = list(allowed_dir)

    if host not in ("127.0.0.1", "localhost", "::1") and not (
        security_cfg.require_auth or security_cfg.api_key
    ):
        err_console.print(
            "[bold yellow]Warning:[/bold yellow] Binding DataGuard API to a non-loopback host "
            "without authentication. Set DATAGUARD_API_KEY and pass --require-auth in production."
        )

    api_app = create_app(db_url=db_url, security_config=security_cfg)
    uvicorn.run(api_app, host=host, port=port)


def main() -> None:
    """Console script entry point."""
    app()


if __name__ == "__main__":
    main()
