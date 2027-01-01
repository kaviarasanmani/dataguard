"""Transparent weighted data quality scoring engine.

Scoring Methodology (v1.0)
--------------------------
1. Each evaluated rule (status in PASSED, FAILED, ERROR) produces a rule-level
   score in ``[0.0, 100.0]``:
   - ERROR -> ``0.0``
   - ``total_records == 0`` -> ``100.0`` if PASSED else ``0.0``
   - Otherwise -> ``100.0 * (passed_records / total_records)``
2. Rules are grouped by their assigned :class:`QualityDimension`.
   To avoid double-counting rows when multiple rules test the same dimension,
   a dimension's score is the arithmetic mean of its evaluated rule scores
   (rather than summing failure counts across rules).
3. If reconciliation was executed, its match ratio contributes to the
   ``CONSISTENCY`` dimension alongside any consistency rules.
4. Overall Quality Score = weighted average across all **available** dimensions,
   with configured weights renormalized to sum to ``1.0`` across dimensions that
   have at least one measurement. Missing dimensions are explicitly reported in
   ``QualityScore.missing_dimensions``.
"""

from __future__ import annotations

from collections import defaultdict

from dataguard.config import DEFAULT_DIMENSION_WEIGHTS, ScoringConfig
from dataguard.core.models import (
    DimensionScore,
    QualityDimension,
    QualityScore,
    ReconciliationResult,
    RuleResult,
    RuleStatus,
)


def compute_rule_score(result: RuleResult) -> float:
    """Compute a single rule's score in [0.0, 100.0]."""
    if result.status == RuleStatus.ERROR:
        return 0.0
    if result.total_records <= 0:
        return 100.0 if result.status == RuleStatus.PASSED else 0.0
    raw = (result.passed_records / result.total_records) * 100.0
    return round(max(0.0, min(100.0, raw)), 2)


def compute_reconciliation_score(recon: ReconciliationResult) -> float:
    """Compute a [0.0, 100.0] consistency score from a ReconciliationResult."""
    total_union = recon.matched_key_count + recon.missing_in_target_count + recon.extra_in_target_count
    if total_union == 0:
        # Both empty -> 100 if no null/dup keys
        has_bad = (
            recon.source_null_key_count > 0
            or recon.target_null_key_count > 0
            or recon.source_duplicate_key_count > 0
            or recon.target_duplicate_key_count > 0
        )
        return 0.0 if has_bad else 100.0

    # Penalize missing keys, extra keys, mismatched rows, duplicates, and null keys without going below 0
    penalty = (
        recon.missing_in_target_count
        + recon.extra_in_target_count
        + recon.mismatched_row_count
        + recon.source_duplicate_key_count
        + recon.target_duplicate_key_count
        + recon.source_null_key_count
        + recon.target_null_key_count
    )
    denominator = max(total_union, recon.source_row_count, recon.target_row_count)
    score = max(0.0, (1.0 - (penalty / denominator))) * 100.0
    return round(min(100.0, score), 2)


def compute_quality_score(
    rule_results: list[RuleResult],
    *,
    reconciliation: ReconciliationResult | None = None,
    config: ScoringConfig | None = None,
) -> QualityScore:
    """Compute transparent overall, dimension-level, and rule-level quality scores."""
    weights = dict(config.weights if config else DEFAULT_DIMENSION_WEIGHTS)
    evaluated = [r for r in rule_results if r.status != RuleStatus.SKIPPED]

    rule_scores: dict[str, float] = {}
    dim_scores_map: dict[QualityDimension, list[float]] = defaultdict(list)
    dim_passed_counts: dict[QualityDimension, int] = defaultdict(int)

    for res in evaluated:
        r_score = compute_rule_score(res)
        rule_scores[res.rule_id] = r_score
        dim_scores_map[res.dimension].append(r_score)
        if res.status == RuleStatus.PASSED:
            dim_passed_counts[res.dimension] += 1

    if reconciliation is not None:
        recon_score = compute_reconciliation_score(reconciliation)
        dim_scores_map[QualityDimension.CONSISTENCY].append(recon_score)
        if reconciliation.is_reconciled:
            dim_passed_counts[QualityDimension.CONSISTENCY] += 1

    available_dims = [d for d in QualityDimension if dim_scores_map.get(d)]
    missing_dims = [d for d in QualityDimension if d not in available_dims]

    if not available_dims:
        return QualityScore(
            overall_score=100.0,
            dimensions=[
                DimensionScore(
                    dimension=d,
                    score=None,
                    weight=weights.get(d, 0.0),
                    effective_weight=0.0,
                    rule_count=0,
                    passed_rule_count=0,
                )
                for d in QualityDimension
            ],
            rule_scores=rule_scores,
            missing_dimensions=missing_dims,
        )

    total_available_weight = sum(weights.get(d, 0.0) for d in available_dims)
    use_equal_weights = total_available_weight <= 0.0

    dimension_entries: list[DimensionScore] = []
    weighted_sum = 0.0
    for dim in QualityDimension:
        raw_w = weights.get(dim, 0.0)
        if dim in available_dims:
            scores = dim_scores_map[dim]
            dim_avg = round(sum(scores) / len(scores), 2)
            eff_w = (1.0 / len(available_dims)) if use_equal_weights else (raw_w / total_available_weight)
            weighted_sum += dim_avg * eff_w
            dimension_entries.append(
                DimensionScore(
                    dimension=dim,
                    score=dim_avg,
                    weight=raw_w,
                    effective_weight=round(eff_w, 4),
                    rule_count=len(scores),
                    passed_rule_count=dim_passed_counts[dim],
                )
            )
        else:
            dimension_entries.append(
                DimensionScore(
                    dimension=dim,
                    score=None,
                    weight=raw_w,
                    effective_weight=0.0,
                    rule_count=0,
                    passed_rule_count=0,
                )
            )

    overall = round(max(0.0, min(100.0, weighted_sum)), 2)
    return QualityScore(
        overall_score=overall,
        dimensions=dimension_entries,
        rule_scores=rule_scores,
        missing_dimensions=missing_dims,
    )
