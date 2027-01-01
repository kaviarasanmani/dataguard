# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |

## Security Design Principles

DataGuard enforces defense-in-depth controls by default:

1. **No arbitrary code execution**: `CUSTOM_PYTHON_RULE` entries in YAML or API payloads can only reference pre-registered Python callables; inline code strings are explicitly rejected.
2. **Safe YAML loading**: All YAML configurations are parsed strictly with `yaml.safe_load`.
3. **API file access sandboxing**: File-based API endpoints validate resolved paths against `ApiSecurityConfig.allowed_data_dirs` to prevent path traversal.
4. **Parameterized SQL and identifier validation**: Table names are validated against a strict allowlist; custom queries reject DDL/DML and multi-statement payloads.
5. **Sensitive data masking**: Configured sensitive columns are replaced with `***MASKED***` in failed row references, reconciliation mismatches, and profiles; log filters redact credentials and connection-string passwords.
6. **Optional API key authentication**: Enable `require_auth=True` and set `DATAGUARD_API_KEY` before exposing the REST API beyond localhost.

## Reporting a Vulnerability

Please **do not** open public GitHub issues for security vulnerabilities.

Instead, report vulnerabilities privately by emailing the maintainers or using GitHub Security Advisories on the repository. Include:

- Affected DataGuard version and Python environment
- Minimal reproduction steps or proof-of-concept
- Potential impact assessment

We aim to acknowledge security reports within 72 hours and provide a remediation timeline within 7 days.
