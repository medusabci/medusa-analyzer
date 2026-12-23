"""Compare scalar features between independent groups or repeated conditions.

Plot Features supplies the prepared subject-level observations.

Relevant Classes and Functions:
- PlotObservation, PlotGroup and ScalarPlotData: Describe the prepared input without importing the frontend.
- GroupSample, SubjectExclusion and Diagnostic: Describe the effective sample and its diagnostics.
- StatisticsPreview: Carries the diagnostics and sample to show before method selection.
- PairwiseComparison and StatisticsReport: Contain the selected inference and display text.
- prepare_plot_statistics: Aligns subjects, checks covariates and computes diagnostics.
- analyze_plot_statistics: Applies the selected method to the preview's sample.

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.participant_covariates: Validates and encodes participant covariates.
- medusa_analyzer.backend.experiments.group_comparison_methods: Implements tests and estimation.
- medusa_analyzer.backend.experiments.group_comparison_report: Formats results for display.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
from scipy import stats
from statsmodels.regression.linear_model import RegressionResults
from statsmodels.stats.diagnostic import het_breuschpagan
from statsmodels.stats.multitest import multipletests

from .group_comparison_methods import (
    ModelNotEstimableError, TestResult, adjusted_omnibus, adjusted_pair, condition_contrasts,
    fit_adjusted, mean_omnibus, mean_pair, rank_omnibus, rank_pair, sphericity,
)
from .group_comparison_report import format_statistics_report
from .participant_covariates import Covariate, covariate_values, encode_covariates, read_participants_tsv


AnalysisMethod = Literal["means", "ranks"]


class PlotObservation(Protocol):
    """Structural interface for a prepared subject observation."""

    @property
    def id(self) -> str:
        """Return the canonical BIDS subject ID."""

    @property
    def values(self) -> np.ndarray:
        """Return the prepared scalar as a zero-dimensional array."""


class PlotGroup(Protocol):
    """Structural interface for a prepared group or condition."""

    @property
    def group_id(self) -> str:
        """Return the stable group or condition identifier."""

    @property
    def name(self) -> str:
        """Return the display label."""

    @property
    def observations(self) -> Sequence[PlotObservation]:
        """Return the observations assigned to the group."""


class ScalarPlotData(Protocol):
    """Structural interface implemented by Plot Features' PreparedPlotData."""

    feature_id: str
    band_id: str
    analysis_mode: str
    observation_unit: str

    @property
    def groups(self) -> Sequence[PlotGroup]:
        """Return the ordered groups or conditions."""


@dataclass(frozen=True, slots=True)
class GroupSample:
    """Store the retained subject IDs and their scalar values in matching order."""

    group_id: str
    name: str
    subject_ids: tuple[str, ...]
    values: tuple[float, ...]

    @property
    def n(self) -> int:
        """Return the number of subjects included in the group or condition."""
        return len(self.subject_ids)


@dataclass(frozen=True, slots=True)
class SubjectExclusion:
    """Identify a subject excluded from one group or from the analysis as a whole."""

    subject_id: str
    group_id: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """Store an assumption diagnostic or explain why it could not be calculated."""

    name: str
    target: str
    sample_sizes: tuple[int, ...]
    statistic: float | None = None
    p_value: float | None = None
    note: str | None = None


@dataclass(frozen=True, slots=True)
class StatisticsPreview:
    """Expose diagnostics before choice and preserve the sample for subsequent inference."""

    feature_id: str
    band_id: str
    analysis_mode: str
    groups: tuple[GroupSample, ...]
    exclusions: tuple[SubjectExclusion, ...]
    diagnostics: tuple[Diagnostic, ...]
    available_methods: tuple[AnalysisMethod, ...]
    participants_path: Path | None = None
    covariate_references: tuple[tuple[str, float | str], ...] = ()
    model_error: str | None = None
    _model: RegressionResults | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class PairwiseComparison:
    """Store a directed comparison and its optional Benjamini–Hochberg p-value."""

    first_group: str
    second_group: str
    test: TestResult
    p_adjusted: float | None = None


@dataclass(frozen=True, slots=True)
class StatisticsReport:
    """Return structured inference and a text rendering of the same results."""

    preview: StatisticsPreview
    method: AnalysisMethod
    alpha: float
    primary: TestResult
    pairwise: tuple[PairwiseComparison, ...] = ()
    post_hoc_note: str | None = None

    @property
    def text(self) -> str:
        """Return the display-ready plain-text report."""
        return format_statistics_report(self)


def _subject_id(value: str) -> str:
    """Check the ID supplied by plot preparation while preserving its exact text."""
    if not isinstance(value, str) or not value.startswith("sub-") or len(value) <= 4 or any(map(str.isspace, value)):
        raise ValueError(f"Expected a prepared BIDS subject ID, got {value!r}.")
    return value


def _sample_inputs(
    groups: Sequence[PlotGroup], expected_subjects: Mapping[str, Iterable[str]], *, paired: bool,
) -> tuple[list[dict[str, float | None]], list[set[str]]]:
    """Index prepared scalar observations and validate independent assignments."""
    if len(groups) < 2:
        raise ValueError("Select at least two groups or conditions.")
    group_ids = {group.group_id for group in groups}
    if len(group_ids) != len(groups) or "" in group_ids:
        raise ValueError("Group IDs must be unique and nonempty.")
    if expected_subjects.keys() - group_ids:
        raise ValueError("The expected subject lists refer to unknown groups.")

    observations = []
    rosters = []
    assigned: set[str] = set()
    for group in groups:
        by_subject = {}
        for observation in group.observations:
            subject_id = _subject_id(observation.id)
            if subject_id in by_subject:
                raise ValueError(f"Duplicate prepared observation for {subject_id} in {group.name}.")
            values = np.asarray(observation.values)
            if values.ndim != 0 or values.dtype.kind not in "biuf":
                raise ValueError(f"Expected one real scalar for {subject_id} in {group.name}.")
            value = float(values.item())
            by_subject[subject_id] = value if math.isfinite(value) else None
        roster = set(by_subject).union(map(_subject_id, expected_subjects.get(group.group_id, ())))
        if not paired and assigned.intersection(roster):
            overlap = ", ".join(sorted(assigned.intersection(roster)))
            raise ValueError(f"Independent groups share subjects: {overlap}.")
        assigned.update(roster)
        observations.append(by_subject)
        rosters.append(roster)
    return observations, rosters


def _complete_samples(
    groups: Sequence[PlotGroup], observations: list[dict[str, float | None]], rosters: list[set[str]],
    *, paired: bool,
) -> tuple[tuple[GroupSample, ...], list[SubjectExclusion]]:
    """Keep a single complete cohort for paired tests and explain missing observations."""
    if paired:
        roster = set.union(*rosters)
        rosters = [roster] * len(groups)

    exclusions = []
    retained = []
    for group, values, roster in zip(groups, observations, rosters):
        eligible = {subject_id for subject_id, value in values.items() if value is not None}
        for subject_id in sorted(roster - eligible):
            reason = "Non-finite observation." if subject_id in values else "No prepared observation."
            exclusions.append(SubjectExclusion(subject_id, group.group_id, reason))
        retained.append(eligible)
    if paired:
        retained = [set.intersection(*retained)] * len(groups)

    samples = []
    for group, values, eligible in zip(groups, observations, retained):
        subject_ids = tuple(sorted(eligible))
        samples.append(GroupSample(group.group_id, group.name, subject_ids,
                                   tuple(values[subject_id] for subject_id in subject_ids)))
    return tuple(samples), exclusions


def _valid_covariates(covariates: Sequence[Covariate], *, paired: bool, group_count: int) -> None:
    """Reject unsupported models and invalid covariate specifications."""
    if covariates and paired and group_count > 2:
        raise ValueError("Within-subject covariate adjustment requires exactly two conditions.")
    names = [covariate.name for covariate in covariates]
    if len(names) != len(set(names)) or "participant_id" in names or any(not name.strip() for name in names):
        raise ValueError("Select distinct covariate columns other than participant_id.")
    for covariate in covariates:
        if covariate.kind not in {"categorical", "numeric"}:
            raise ValueError(f"Unknown covariate type for {covariate.name}: {covariate.kind}.")
        if covariate.kind == "numeric" and covariate.reference is not None:
            try:
                valid = math.isfinite(float(covariate.reference))
            except (TypeError, ValueError):
                valid = False
            if not valid:
                raise ValueError(f"Reference for {covariate.name} must be a finite number.")


def _join_participants(
    groups: tuple[GroupSample, ...], covariates: Sequence[Covariate], exclusions: list[SubjectExclusion],
    *, paired: bool, derivatives_path: str | Path | None, participants_path: str | Path | None,
) -> tuple[tuple[GroupSample, ...], list[tuple[float | str, ...]], Path]:
    """Join subject rows once and keep only observations with all selected covariates."""
    table = read_participants_tsv(derivatives_path, participants_path=participants_path)
    missing_columns = [covariate.name for covariate in covariates if covariate.name not in table.columns]
    if missing_columns:
        raise ValueError(f"{table.path} is missing covariate columns: {', '.join(missing_columns)}.")

    rows = {}
    for group in groups[:1] if paired else groups:
        for subject_id in group.subject_ids:
            values, reasons = covariate_values(table.rows.get(subject_id), covariates)
            if reasons:
                exclusions.extend(SubjectExclusion(subject_id, None, reason) for reason in reasons)
            else:
                rows[subject_id] = values
    retained = tuple(replace(group, subject_ids=tuple(key for key in group.subject_ids if key in rows),
                             values=tuple(value for key, value in zip(group.subject_ids, group.values) if key in rows))
                     for group in groups)
    return retained, list(rows.values()), table.path


def _shapiro(target: str, values: np.ndarray) -> Diagnostic:
    """Return a Shapiro–Wilk diagnostic within the documented sample range."""
    n = values.size
    reason = None
    if not 3 <= n <= 5_000:
        reason = "The Shapiro–Wilk p-value is reported for samples of 3 to 5,000 observations."
    elif np.ptp(values) == 0:
        reason = "The values are constant."
    if reason:
        return Diagnostic("Shapiro–Wilk", target, (n,), note=reason)
    result = stats.shapiro(values)
    return Diagnostic("Shapiro–Wilk", target, (n,), float(result.statistic), float(result.pvalue))


def _brown_forsythe(samples: tuple[np.ndarray, ...], target: str) -> Diagnostic:
    """Check variance homogeneity with median-centered Levene's test."""
    sizes = tuple(sample.size for sample in samples)
    name = "Levene (Brown–Forsythe)"
    if min(sizes) < 2:
        return Diagnostic(name, target, sizes, note="At least two observations per group are required.")
    deviations = [np.abs(sample - np.median(sample)) for sample in samples]
    if not any(np.ptp(values) > 0 for values in deviations):
        return Diagnostic(name, target, sizes, note="The within-group variation of absolute deviations is zero.")
    result = stats.levene(*samples, center="median")
    return Diagnostic(name, target, sizes, float(result.statistic), float(result.pvalue))


def _diagnostics(
    groups: tuple[GroupSample, ...], samples: tuple[np.ndarray, ...], *, paired: bool,
    model: RegressionResults | None, model_error: str | None,
) -> tuple[Diagnostic, ...]:
    """Describe the assumptions for the retained data without selecting a method."""
    if model_error:
        return (Diagnostic("Shapiro–Wilk", "Adjusted model residuals", (), note=model_error),)
    if not paired:
        suffix = "values"
        if model is not None:
            samples = tuple(np.split(model.resid, np.cumsum([sample.size for sample in samples[:-1]])))
            suffix = "model residuals"
        normality = tuple(_shapiro(f"{group.name} ({group.group_id}) {suffix}", sample)
                          for group, sample in zip(groups, samples))
        return (*normality, _brown_forsythe(samples, f"Between-group {suffix}"))

    if model is not None:
        target = "Paired difference model residuals"
        name = "Koenker–Breusch–Pagan"
        squared = model.resid ** 2
        sizes = (len(squared),)
        if np.ptp(squared) <= np.finfo(float).eps * len(squared) * np.max(squared):
            variance = Diagnostic(name, target, sizes, note="The squared residuals are constant.")
        else:
            statistic, p_value, *_ = het_breuschpagan(model.resid, model.model.exog)
            variance = Diagnostic(name, target, sizes, float(statistic), float(p_value))
        return (_shapiro(target, model.resid), variance)
    if len(samples) == 2:
        return (_shapiro(f"Paired differences ({groups[1].name} minus {groups[0].name})", samples[1] - samples[0]),)
    contrasts = condition_contrasts(samples)
    normality = tuple(_shapiro(f"Within-subject Helmert contrast {index}", values)
                      for index, values in enumerate(contrasts.T, 1))
    epsilon = sphericity(contrasts)
    return (*normality, Diagnostic("Greenhouse–Geisser epsilon", "Within-subject sphericity", (len(contrasts),),
                                   epsilon, note="Epsilon is undefined for this sample." if epsilon is None else None))


def prepare_plot_statistics(
    data: ScalarPlotData, *, expected_subjects: Mapping[str, Iterable[str]] | None = None,
    covariates: Sequence[Covariate] = (), derivatives_path: str | Path | None = None,
    participants_path: str | Path | None = None,
) -> StatisticsPreview:
    """Prepare sample diagnostics for display before the user chooses the test family.

    Parameters
    ----------
    data : ScalarPlotData
        Ordered groups of prepared Plot Features observations, with one real value
        per BIDS subject in each group or condition. Plot aggregation is upstream.
    expected_subjects : mapping of str to iterable of str, optional
        Assigned subject IDs by group ID, including subjects with no observation.
        Within-subject analysis uses the union of the supplied and observed IDs.
    covariates : sequence of Covariate, optional
        Explicitly typed columns for an additive between-subject model or a model
        of differences between two conditions. Numeric references default to
        the retained sample mean and categorical references to the first level.
    derivatives_path, participants_path : str or Path, optional
        The active derivatives folder and an optional explicit TSV override.
        Missing default files raise ParticipantsFileRequiredError when adjustment
        is requested. Invalid tables raise ValueError.

    Returns
    -------
    StatisticsPreview
        Effective samples, exclusions, diagnostics and applicable methods. Pass
        this same preview to analyze_plot_statistics after method selection.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.backend.experiments.participant_covariates: Supplies validated subject covariates.
    - medusa_analyzer.backend.experiments.group_comparison_methods.fit_adjusted: Supplies model residuals.
    """
    if data.analysis_mode not in {"between", "within"} or data.observation_unit != "subject":
        raise ValueError("Statistics require subject-level observations in between or within mode.")
    paired = data.analysis_mode == "within"
    _valid_covariates(covariates, paired=paired, group_count=len(data.groups))
    observations, rosters = _sample_inputs(data.groups, expected_subjects or {}, paired=paired)
    groups, exclusions = _complete_samples(data.groups, observations, rosters, paired=paired)
    references, table_path, model, model_error = (), None, None, None
    if covariates:
        groups, rows, table_path = _join_participants(
            groups, covariates, exclusions, paired=paired,
            derivatives_path=derivatives_path, participants_path=participants_path,
        )
    samples = tuple(np.asarray(group.values) for group in groups)
    if covariates:
        if rows and all(sample.size for sample in samples):
            design, references = encode_covariates(rows, covariates)
            try:
                model = fit_adjusted(samples, design, paired=paired)
            except ModelNotEstimableError as error:
                model_error = str(error)
        else:
            model_error = "Insufficient complete observations for the adjusted model."
    diagnostics = _diagnostics(groups, samples, paired=paired, model=model, model_error=model_error)
    return StatisticsPreview(data.feature_id, data.band_id, data.analysis_mode, groups, tuple(exclusions), diagnostics,
                             ("means",) if covariates else ("means", "ranks"), table_path, references,
                             model_error, model)


def analyze_plot_statistics(
    preview: StatisticsPreview, method: AnalysisMethod, *, alpha: float = 0.05,
) -> StatisticsReport:
    """Run the explicitly selected, two-sided comparisons and build the report.

    A significant global test gates post hoc comparisons for more than two
    groups. Benjamini–Hochberg is applied over the planned family. Undefined
    tests contribute no rejection and retain missing raw and adjusted p-values.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.backend.experiments.group_comparison_methods: Supplies scalar contrasts and estimates.
    """
    if method not in preview.available_methods:
        raise ValueError(f"Method {method!r} is unavailable. Choose from {', '.join(preview.available_methods)}.")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between zero and one.")
    groups = preview.groups
    count = len(groups)
    paired = preview.analysis_mode == "within"
    model = preview._model
    if preview.model_error:
        name = "Paired difference regression (HC3)" if paired else "ANCOVA (HC3)"
        primary = TestResult(name, "t" if count == 2 else "F", reason=preview.model_error)
        return StatisticsReport(preview, method, alpha, primary)

    samples = tuple(np.asarray(group.values) for group in groups)

    def compare(first: int, second: int) -> TestResult:
        """Run a directional effect contrast using the selected test family."""
        if model is not None:
            return adjusted_pair(model, first, second, paired=paired)
        test = mean_pair if method == "means" else rank_pair
        return test(samples[first], samples[second], paired=paired)

    if count == 2:
        return StatisticsReport(preview, method, alpha, compare(0, 1))
    if model is not None:
        primary = adjusted_omnibus(model, count)
    elif method == "ranks":
        primary = rank_omnibus(samples, paired=paired)
    else:
        contrasts = condition_contrasts(samples) if paired else None
        epsilon = next((item.statistic for item in preview.diagnostics if item.name == "Greenhouse–Geisser epsilon"), None)
        primary = mean_omnibus(samples, contrasts=contrasts, epsilon=epsilon)

    if primary.p_value is None or primary.p_value >= alpha:
        note = "The global contrast is unavailable." if primary.p_value is None else "The global contrast did not meet alpha."
        return StatisticsReport(preview, method, alpha, primary, post_hoc_note=note)

    pairs = [PairwiseComparison(groups[i].group_id, groups[j].group_id, compare(i, j))
             for i, j in combinations(range(count), 2)]
    # Keep undefined comparisons in the planned family without reporting an invented p-value for them.
    adjusted = multipletests([pair.test.p_value if pair.test.p_value is not None else 1.0 for pair in pairs],
                             method="fdr_bh")[1]
    pairwise = tuple(replace(pair, p_adjusted=float(value)) if pair.test.p_value is not None else pair
                     for pair, value in zip(pairs, adjusted))
    return StatisticsReport(preview, method, alpha, primary, pairwise)
