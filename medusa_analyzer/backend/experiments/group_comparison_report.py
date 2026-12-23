"""Render group and condition comparisons as a plain-text report.

Relevant Classes and Functions:
- format_statistics_report: Renders sample sizes, exclusions, diagnostics and inference.

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.group_comparison: Defines the report and its diagnostics.
- medusa_analyzer.backend.experiments.group_comparison_methods: Defines individual test results.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .group_comparison import StatisticsReport
    from .group_comparison_methods import TestResult


def _format_test(test: TestResult) -> str:
    """Render a single contrast and any available pointwise confidence interval."""
    if test.reason:
        return f"{test.name} — unavailable. {test.reason}"
    statistic = test.statistic_label
    if test.degrees_of_freedom:
        statistic += f"({', '.join(f'{value:.6g}' for value in test.degrees_of_freedom)})"
    result = f"{test.name}. {statistic} = {test.statistic:.6g}, p = {test.p_value:.6g}"
    if test.p_value_method:
        result += f" ({test.p_value_method})"
    if test.nonzero_pairs is not None:
        result += f", nonzero pairs = {test.nonzero_pairs}"
    if test.effect is not None:
        result += f". {test.effect_label} = {test.effect:.6g}"
    if test.confidence_interval is not None:
        low, high = test.confidence_interval
        result += f", pointwise 95% CI [{low:.6g}, {high:.6g}]"
    return result


def format_statistics_report(report: StatisticsReport) -> str:
    """Render the selected analysis and its effective sample as display-ready text."""
    preview = report.preview
    groups = preview.groups
    labels = {group.group_id: group.name if group.name == group.group_id else f"{group.name} ({group.group_id})"
              for group in groups}
    mode = "Within subject" if preview.analysis_mode == "within" else "Between subjects"
    feature = f"{preview.feature_id} / {preview.band_id}" if preview.band_id else preview.feature_id
    lines = [f"{feature} — {mode}, {report.method} (alpha = {report.alpha:g})", "", "Effective sample sizes"]
    lines.extend(f"- {labels[group.group_id]}: n = {group.n}" for group in groups)
    if preview.analysis_mode == "within":
        lines.append("Each condition uses the same complete subjects.")
    if preview.participants_path is not None:
        lines.append(f"Participants table: {preview.participants_path}")
    if preview.covariate_references:
        references = ", ".join(f"{name} = {value}" for name, value in preview.covariate_references)
        lines.append(f"Covariate references: {references}")

    if preview.exclusions:
        lines.extend(("", "Excluded subjects"))
        for exclusion in preview.exclusions:
            scope = f" ({labels[exclusion.group_id]})" if exclusion.group_id is not None else ""
            lines.append(f"- {exclusion.subject_id}{scope}: {exclusion.reason}")

    lines.extend(("", "Diagnostics"))
    for diagnostic in preview.diagnostics:
        text = f"- {diagnostic.name} on {diagnostic.target}"
        if diagnostic.sample_sizes:
            text += f" (n = {', '.join(map(str, diagnostic.sample_sizes))})"
        if diagnostic.statistic is not None:
            text += f": statistic = {diagnostic.statistic:.6g}"
        if diagnostic.p_value is not None:
            text += f", p = {diagnostic.p_value:.6g}"
        if diagnostic.note:
            text += f". {diagnostic.note}"
        lines.append(text)

    heading = f"Direct contrast: {labels[groups[1].group_id]} minus {labels[groups[0].group_id]}" if len(groups) == 2 else "Global test"
    lines.extend(("", heading, _format_test(report.primary)))
    if report.pairwise:
        lines.extend(("", "Pairwise comparisons (Benjamini–Hochberg FDR)"))
        for pair in report.pairwise:
            direction = f"{labels[pair.second_group]} minus {labels[pair.first_group]}"
            text = f"- {direction}: {_format_test(pair.test)}"
            if pair.p_adjusted is not None:
                text += f". Benjamini–Hochberg adjusted p = {pair.p_adjusted:.6g}"
            lines.append(text)
        if any(pair.p_adjusted is None for pair in report.pairwise):
            lines.append("Undefined contrasts are counted in the correction family with no rejection.")
    elif report.post_hoc_note:
        lines.append(f"Post hoc comparisons were skipped. {report.post_hoc_note}")
    return "\n".join(lines)
