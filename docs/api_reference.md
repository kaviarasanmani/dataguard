# REST API Reference

Start the FastAPI service locally:

```bash
dataguard serve --host 127.0.0.1 --port 8000
```

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs`.

## Authentication & Path Sandboxing

Before exposing DataGuard beyond localhost:
1. Set `DATAGUARD_API_KEY` and `DATAGUARD_REQUIRE_AUTH=true` in the environment (or pass `--require-auth` to `dataguard serve`).
2. Send requests with the `X-API-Key: <token>` header.
3. File-path requests are restricted to `DATAGUARD_ALLOWED_DATA_DIRS` / `ApiSecurityConfig.allowed_data_dirs` (default: `["datasets"]`); traversal attempts receive `403 Forbidden`.

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Service status, version, available engines, ValidateX availability |
| `GET` | `/api/v1/datasets` | List datasets recorded in metadata store |
| `POST` | `/api/v1/validate` | Validate inline JSON records or an allowed file path |
| `POST` | `/api/v1/reconcile` | Reconcile source and target datasets |
| `POST` | `/api/v1/profile` | Compute statistical profile for a dataset |
| `GET` | `/api/v1/executions` | Paginated execution history (`limit`, `offset`, `dataset_name`) |
| `GET` | `/api/v1/executions/{execution_id}` | Fetch full execution record by ID |
| `GET` | `/api/v1/executions/{execution_id}/report` | Render report (`?format=json\|html\|csv`) |
| `GET` | `/api/v1/quality/{dataset_name}` | Latest score and historical quality trend for a dataset |
