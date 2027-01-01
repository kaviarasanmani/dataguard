"""Self-contained, responsive HTML report generator with SVG score gauge and trend chart."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, select_autoescape

from dataguard.core.interfaces import ReportWriter
from dataguard.core.models import ExecutionRecord

_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DataGuard Report — {{ record.dataset_name }} ({{ record.execution_id }})</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-alt: #0b1220;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --pass: #22c55e;
      --fail: #ef4444;
      --warn: #f59e0b;
      --info: #38bdf8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .container { max-width: 1180px; margin: 0 auto; }
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 16px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 24px;
    }
    h1 { margin: 0; font-size: 1.65rem; letter-spacing: -0.02em; }
    h2 { font-size: 1.15rem; margin: 28px 0 12px; color: #e2e8f0; border-left: 3px solid var(--info); padding-left: 10px; }
    .meta { color: var(--muted); font-size: 0.9rem; }
    .badge {
      display: inline-block; padding: 3px 10px; border-radius: 999px;
      font-size: 0.78rem; font-weight: 700; text-transform: uppercase;
    }
    .badge-PASSED { background: rgba(34,197,94,.18); color: var(--pass); }
    .badge-FAILED, .badge-ERROR { background: rgba(239,68,68,.18); color: var(--fail); }
    .badge-WARN { background: rgba(245,158,11,.18); color: var(--warn); }
    .badge-SKIPPED { background: rgba(148,163,184,.18); color: var(--muted); }
    .grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 16px; margin-bottom: 24px;
    }
    .card {
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 12px; padding: 18px;
    }
    .card-label { font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
    .card-value { font-size: 1.85rem; font-weight: 700; margin-top: 6px; }
    .table-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; }
    table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
    th, td { padding: 11px 14px; text-align: left; border-bottom: 1px solid var(--border); }
    th { background: var(--surface-alt); color: var(--muted); font-size: 0.78rem; text-transform: uppercase; }
    tr:last-child td { border-bottom: none; }
    .alert {
      background: rgba(239,68,68,.12); border: 1px solid rgba(239,68,68,.4);
      border-radius: 10px; padding: 14px 16px; margin-bottom: 20px; color: #fecaca;
    }
    .warn-box {
      background: rgba(245,158,11,.12); border: 1px solid rgba(245,158,11,.35);
      border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; color: #fde68a;
    }
    .svg-box { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
    footer { margin-top: 36px; text-align: center; color: var(--muted); font-size: 0.82rem; }
    code { background: var(--surface-alt); padding: 2px 6px; border-radius: 4px; font-size: 0.85em; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>DataGuard Quality Report</h1>
        <div class="meta">
          Dataset: <strong>{{ record.dataset_name }}</strong> &middot;
          Execution: <code>{{ record.execution_id }}</code> &middot;
          Engine: <code>{{ record.engine }}</code> &middot;
          Duration: {{ "%.1f"|format(record.duration_ms) }} ms
        </div>
      </div>
      <div>
        <span class="badge badge-{{ record.status.value }}">{{ record.status.value }}</span>
      </div>
    </header>

    {% if not record.quality_gate_passed %}
    <div class="alert">
      <strong>Quality Gate Failed:</strong>
      <ul>
        {% for reason in record.quality_gate_reasons %}
        <li>{{ reason }}</li>
        {% endfor %}
      </ul>
    </div>
    {% endif %}

    <section class="grid">
      <div class="card">
        <div class="card-label">Overall Quality Score</div>
        <div class="card-value">
          {% if record.quality_score %}{{ "%.1f"|format(record.quality_score.overall_score) }} / 100{% else %}N/A{% endif %}
        </div>
      </div>
      <div class="card">
        <div class="card-label">Rules Passed / Total</div>
        <div class="card-value">{{ record.passed_rules }} / {{ record.total_rules }}</div>
      </div>
      <div class="card">
        <div class="card-label">Failed Rules</div>
        <div class="card-value" style="color: {% if record.failed_rules > 0 %}var(--fail){% else %}var(--pass){% endif %};">
          {{ record.failed_rules }}
        </div>
      </div>
      <div class="card">
        <div class="card-label">Quality Gate</div>
        <div class="card-value" style="color: {% if record.quality_gate_passed %}var(--pass){% else %}var(--fail){% endif %};">
          {{ "PASSED" if record.quality_gate_passed else "FAILED" }}
        </div>
      </div>
    </section>

    {% if record.quality_score %}
    <h2>Quality Score Dimensions</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Dimension</th><th>Score</th><th>Configured Weight</th><th>Effective Weight</th><th>Rules (Passed/Total)</th></tr>
        </thead>
        <tbody>
          {% for dim in record.quality_score.dimensions %}
          <tr>
            <td><strong>{{ dim.dimension.value|title }}</strong></td>
            <td>{% if dim.score is not none %}{{ "%.2f"|format(dim.score) }}{% else %}<span class="meta">Not Measured</span>{% endif %}</td>
            <td>{{ "%.2f"|format(dim.weight) }}</td>
            <td>{{ "%.2f"|format(dim.effective_weight) }}</td>
            <td>{{ dim.passed_rule_count }} / {{ dim.rule_count }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}

    {% if record.rule_results %}
    <h2>Validation Rule Results</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Rule ID</th><th>Name</th><th>Type</th><th>Column</th>
            <th>Severity</th><th>Status</th><th>Failed / Total</th><th>Failure %</th>
          </tr>
        </thead>
        <tbody>
          {% for rr in record.rule_results %}
          <tr>
            <td><code>{{ rr.rule_id }}</code></td>
            <td>{{ rr.rule_name }}</td>
            <td><code>{{ rr.rule_type.value }}</code></td>
            <td>{{ rr.column or "—" }}</td>
            <td>{{ rr.severity.value }}</td>
            <td><span class="badge badge-{{ rr.status.value }}">{{ rr.status.value }}</span></td>
            <td>{{ rr.failed_records }} / {{ rr.total_records }}</td>
            <td>{{ "%.2f"|format(rr.failure_percentage) }}%</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}

    {% if record.reconciliation %}
    {% set rec = record.reconciliation %}
    <h2>Source-to-Target Reconciliation</h2>
    <section class="grid">
      <div class="card">
        <div class="card-label">Reconciliation Status</div>
        <div class="card-value" style="color: {% if rec.is_reconciled %}var(--pass){% else %}var(--fail){% endif %};">
          {{ "MATCHED" if rec.is_reconciled else "MISMATCH" }}
        </div>
      </div>
      <div class="card">
        <div class="card-label">Source / Target Rows</div>
        <div class="card-value">{{ rec.source_row_count }} / {{ rec.target_row_count }}</div>
      </div>
      <div class="card">
        <div class="card-label">Missing / Extra Keys</div>
        <div class="card-value">{{ rec.missing_in_target_count }} / {{ rec.extra_in_target_count }}</div>
      </div>
      <div class="card">
        <div class="card-label">Duplicate Keys (Src / Tgt)</div>
        <div class="card-value">{{ rec.source_duplicate_key_count }} / {{ rec.target_duplicate_key_count }}</div>
      </div>
      <div class="card">
        <div class="card-label">Field Mismatch Rows</div>
        <div class="card-value">{{ rec.mismatched_row_count }}</div>
      </div>
    </section>

    {% if rec.column_mismatches %}
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Primary Key</th><th>Column</th><th>Source Value</th><th>Target Value</th><th>Difference</th></tr>
        </thead>
        <tbody>
          {% for m in rec.column_mismatches %}
          <tr>
            <td><code>{{ m.primary_key }}</code></td>
            <td>{{ m.column }}</td>
            <td>{{ m.source_value }}</td>
            <td>{{ m.target_value }}</td>
            <td><code>{{ m.difference_type }}</code></td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}
    {% endif %}

    {% if record.schema_diff and record.schema_diff.changes %}
    <h2>Schema Drift Findings</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Change Type</th><th>Column</th><th>Previous</th><th>Current</th><th>Policy</th><th>Message</th></tr>
        </thead>
        <tbody>
          {% for ch in record.schema_diff.changes %}
          <tr>
            <td><code>{{ ch.change_type }}</code></td>
            <td>{{ ch.column }}</td>
            <td>{{ ch.previous_value }}</td>
            <td>{{ ch.current_value }}</td>
            <td>{{ ch.action.value }}</td>
            <td>{{ ch.message }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}

    {% if record.anomalies %}
    <h2>Statistical Anomaly Warnings</h2>
    {% for anom in record.anomalies %}
    <div class="warn-box">
      <strong>[{{ anom.method }}] {{ anom.metric_name }}</strong>
      {% if anom.column %}(column: <code>{{ anom.column }}</code>){% endif %}:
      {{ anom.message }}
    </div>
    {% endfor %}
    {% endif %}

    {% if trend_points and trend_points|length > 1 %}
    <h2>Historical Quality Trend</h2>
    <div class="svg-box">
      <svg viewBox="0 0 600 160" width="100%" height="160" role="img" aria-label="Quality Score Trend">
        <line x1="40" y1="20" x2="580" y2="20" stroke="#334155" stroke-dasharray="4" />
        <line x1="40" y1="80" x2="580" y2="80" stroke="#334155" stroke-dasharray="4" />
        <line x1="40" y1="140" x2="580" y2="140" stroke="#334155" />
        <text x="8" y="24" fill="#94a3b8" font-size="10">100</text>
        <text x="14" y="84" fill="#94a3b8" font-size="10">50</text>
        <text x="20" y="144" fill="#94a3b8" font-size="10">0</text>
        <polyline fill="none" stroke="#38bdf8" stroke-width="2.5" points="{{ trend_polyline }}" />
        {% for pt in trend_points %}
        <circle cx="{{ pt.x }}" cy="{{ pt.y }}" r="4" fill="#22c55e">
          <title>{{ pt.execution_id }}: {{ pt.score }}</title>
        </circle>
        {% endfor %}
      </svg>
    </div>
    {% endif %}

    <footer>
      Generated by DataGuard &middot; Sensitive columns are masked; raw dataset records are not embedded.
    </footer>
  </div>
</body>
</html>
"""


class HtmlReportWriter(ReportWriter):
    """Generates self-contained responsive HTML reports using auto-escaped Jinja2."""

    format_name: str = "html"

    def __init__(self) -> None:
        self._env = Environment(autoescape=select_autoescape(["html", "xml"]))
        self._template = self._env.from_string(_HTML_TEMPLATE)

    @staticmethod
    def _build_trend_svg(history: list[ExecutionRecord] | None) -> tuple[list[dict[str, object]], str]:
        if not history or len(history) < 2:
            return [], ""
        chron = [h for h in reversed(history) if h.quality_score is not None]
        if len(chron) < 2:
            return [], ""
        points: list[dict[str, object]] = []
        n = len(chron)
        for idx, rec in enumerate(chron):
            assert rec.quality_score is not None
            score = rec.quality_score.overall_score
            x = round(40.0 + (idx / (n - 1)) * 540.0, 1)
            y = round(140.0 - (score / 100.0) * 120.0, 1)
            points.append({"x": x, "y": y, "score": score, "execution_id": rec.execution_id})
        polyline = " ".join(f"{p['x']},{p['y']}" for p in points)
        return points, polyline

    def render(
        self,
        record: ExecutionRecord,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> str:
        trend_points, trend_polyline = self._build_trend_svg(history)
        return str(
            self._template.render(
                record=record,
                trend_points=trend_points,
                trend_polyline=trend_polyline,
            )
        )

    def write(
        self,
        record: ExecutionRecord,
        output_path: str | Path,
        *,
        history: list[ExecutionRecord] | None = None,
    ) -> Path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.render(record, history=history), encoding="utf-8")
        return path
