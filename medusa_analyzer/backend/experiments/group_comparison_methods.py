"""Test group or condition contrasts on prepared independent or paired samples.

Relevant Classes and Functions:
- TestResult: Stores a contrast statistic, p-value and optional effect estimate.
- mean_pair and rank_pair: Compare the second sample with the first.
- mean_omnibus and rank_omnibus: Compare three or more samples.
- fit_adjusted, adjusted_pair and adjusted_omnibus: Fit and contrast an HC3 model.
- condition_contrasts and sphericity: Describe repeated-measures assumptions.

MEDUSA Analyzer Dependencies:
- None
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import linalg, stats
from statsmodels.regression.linear_model import OLS, RegressionResults
from statsmodels.stats.oneway import anova_oneway


_RESAMPLES = 9_999
_RESAMPLE_BATCH = 128


class ModelNotEstimableError(ValueError):
    """Signal that the retained observations cannot estimate the adjusted model."""


@dataclass(frozen=True, slots=True)
class TestResult:
    """Store the inferential result, or the reason the test is undefined."""

    name: str
    statistic_label: str
    statistic: float | None = None
    p_value: float | None = None
    degrees_of_freedom: tuple[float, ...] = ()
    effect: float | None = None
    effect_label: str | None = None
    confidence_interval: tuple[float, float] | None = None
    reason: str | None = None
    p_value_method: str | None = None
    nonzero_pairs: int | None = None


def mean_pair(first: np.ndarray, second: np.ndarray, *, paired: bool) -> TestResult:
    """Test a mean difference and return a pointwise 95% confidence interval."""
    name = "Paired t-test" if paired else "Welch t-test"
    if min(first.size, second.size) < 2:
        return TestResult(name, "t", reason="At least two observations per sample are required.")
    differences = second - first if paired else None
    variance = np.var(differences) if paired else np.var(first) + np.var(second)
    if variance == 0:
        return TestResult(name, "t", reason="The estimated standard error is zero.")
    result = stats.ttest_1samp(differences, 0) if paired else stats.ttest_ind(second, first, equal_var=False)
    interval = result.confidence_interval()
    effect = np.mean(differences) if paired else np.mean(second) - np.mean(first)
    return TestResult(name, "t", float(result.statistic), float(result.pvalue), (float(result.df),),
                      float(effect), "Mean difference", (float(interval.low), float(interval.high)))


def _permutation_method() -> stats.PermutationMethod:
    """Build a reproducible exact or Monte Carlo reference distribution."""
    return stats.PermutationMethod(n_resamples=_RESAMPLES, batch=_RESAMPLE_BATCH, random_state=0)


def _signed_rank(first: np.ndarray, second: np.ndarray) -> TestResult:
    """Test paired signed ranks and retain the directional rank-biserial effect."""
    name = "Wilcoxon signed-rank test"
    differences = second - first
    nonzero = differences[differences != 0]
    count = nonzero.size
    if count == 0:
        return TestResult(name, "W", reason="All paired differences are zero.", nonzero_pairs=0)
    absolute = np.abs(nonzero)
    if count <= 50 and np.unique(absolute).size == count:
        method, method_name = "exact", "exact"
    elif count <= 50:
        method, method_name = _permutation_method(), "sign permutation"
    else:
        method, method_name = "approx", "normal approximation"
    result = stats.wilcoxon(nonzero, method=method)
    ranks = stats.rankdata(absolute)
    effect = float(np.dot(np.sign(nonzero), ranks) / ranks.sum())
    return TestResult(name, "W", float(result.statistic), float(result.pvalue),
                      effect=effect, effect_label="Rank-biserial correlation",
                      p_value_method=method_name, nonzero_pairs=count)


def rank_pair(first: np.ndarray, second: np.ndarray, *, paired: bool) -> TestResult:
    """Compare locations by ranks and retain the signed rank-biserial effect."""
    name = "Wilcoxon signed-rank test" if paired else "Mann–Whitney U test"
    if min(first.size, second.size) < 2:
        return TestResult(name, "W" if paired else "U", reason="At least two observations per sample are required.")
    if paired:
        return _signed_rank(first, second)

    pooled = np.concatenate((first, second))
    ties = np.unique(pooled).size < pooled.size
    if not ties and min(first.size, second.size) <= 8:
        method, method_name = "exact", "exact"
    elif ties and min(first.size, second.size) <= 10:
        method, method_name = _permutation_method(), "label permutation"
    else:
        method, method_name = "asymptotic", "normal approximation"
    result = stats.mannwhitneyu(second, first, method=method)
    effect = 2 * result.statistic / (first.size * second.size) - 1
    return TestResult(name, "U", float(result.statistic), float(result.pvalue),
                      effect=float(effect), effect_label="Rank-biserial correlation", p_value_method=method_name)


def condition_contrasts(samples: tuple[np.ndarray, ...]) -> np.ndarray:
    """Project complete observations onto orthonormal within-subject contrasts."""
    return np.column_stack(samples) @ linalg.helmert(len(samples)).T


def sphericity(contrasts: np.ndarray) -> float | None:
    """Return Greenhouse–Geisser epsilon from the covariance of the condition contrasts."""
    if len(contrasts) < 2:
        return None
    centered = contrasts - contrasts.mean(axis=0)
    cross_product = centered.T @ centered
    total = np.sum(cross_product ** 2)
    if total == 0:
        return None
    count = contrasts.shape[1]
    return float(np.clip(np.trace(cross_product) ** 2 / (count * total), 1 / count, 1))


def mean_omnibus(
    samples: tuple[np.ndarray, ...], *, contrasts: np.ndarray | None, epsilon: float | None,
) -> TestResult:
    """Run Welch ANOVA or a Greenhouse–Geisser corrected repeated-measures ANOVA."""
    paired = contrasts is not None
    name = "Repeated-measures ANOVA (Greenhouse–Geisser)" if paired else "Welch ANOVA"
    if min(sample.size for sample in samples) < 2:
        return TestResult(name, "F", reason="At least two observations per sample are required.")
    if not paired:
        if any(np.var(sample) == 0 for sample in samples):
            return TestResult(name, "F", reason="Welch ANOVA requires positive variance in each group.")
        result = anova_oneway(samples, use_var="unequal")
        return TestResult(name, "F", float(result.statistic), float(result.pvalue), tuple(map(float, result.df)))
    if epsilon is None:
        return TestResult(name, "F", reason="The within-subject error variance is zero.")

    # Orthonormal contrasts remove subject offsets and preserve the condition sums of squares.
    n_subjects, n_contrasts = contrasts.shape
    means = contrasts.mean(axis=0)
    numerator = n_subjects * np.sum(means ** 2) / n_contrasts
    denominator = np.sum((contrasts - means) ** 2) / ((n_subjects - 1) * n_contrasts)
    statistic = float(numerator / denominator)
    df = (epsilon * n_contrasts, epsilon * n_contrasts * (n_subjects - 1))
    return TestResult(name, "F", statistic, float(stats.f.sf(statistic, *df)), df)


def rank_omnibus(samples: tuple[np.ndarray, ...], *, paired: bool) -> TestResult:
    """Run Friedman or Kruskal–Wallis with a permutation p-value for small designs."""
    name, label = ("Friedman test", "χ²") if paired else ("Kruskal–Wallis test", "H")
    minimum_size = min(sample.size for sample in samples)
    if minimum_size < 2:
        return TestResult(name, label, reason="At least two observations per sample are required.")
    if paired and np.all(np.ptp(np.column_stack(samples), axis=1) == 0):
        return TestResult(name, label, reason="All conditions are tied within each subject.")
    if not paired and np.ptp(np.concatenate(samples)) == 0:
        return TestResult(name, label, reason="All observations are tied.")

    test = stats.friedmanchisquare if paired else stats.kruskal
    result = test(*samples)
    use_permutation = (minimum_size <= 10 or len(samples) <= 6) if paired else minimum_size < 5
    if not use_permutation:
        return TestResult(name, label, float(result.statistic), float(result.pvalue),
                          (float(len(samples) - 1),), p_value_method="chi-square approximation")

    def statistic(*groups: np.ndarray, axis: int) -> np.ndarray:
        """Evaluate the same rank statistic on permuted labels."""
        return test(*groups, axis=axis).statistic

    permuted = stats.permutation_test(
        samples, statistic, permutation_type="samples" if paired else "independent", alternative="greater",
        n_resamples=_RESAMPLES, batch=_RESAMPLE_BATCH, random_state=0,
    )
    return TestResult(name, label, float(result.statistic), float(permuted.pvalue),
                      p_value_method="within-subject permutation" if paired else "label permutation")


def fit_adjusted(
    samples: tuple[np.ndarray, ...], covariates: np.ndarray, *, paired: bool,
) -> RegressionResults:
    """Fit an additive group model or an adjusted model of paired differences."""
    if paired:
        outcome = samples[1] - samples[0]
        design = np.column_stack((np.ones(outcome.size), covariates))
    else:
        outcome = np.concatenate(samples)
        membership = np.repeat(np.arange(len(samples)), [sample.size for sample in samples])
        indicators = membership[:, None] == np.arange(1, len(samples))
        design = np.column_stack((np.ones(outcome.size), indicators, covariates))
    n_rows, n_columns = design.shape
    if n_rows <= n_columns or any(sample.size == 0 for sample in samples):
        raise ModelNotEstimableError("Insufficient complete observations for the adjusted model.")
    if np.linalg.matrix_rank(design) < n_columns:
        raise ModelNotEstimableError("The adjusted design is rank deficient. Check for constant or confounded predictors.")

    fitted = OLS(outcome, design).fit()
    # HC3 divides by squared (1 - leverage), which is undefined for saturated rows.
    basis, _ = np.linalg.qr(design)
    if np.any(np.sum(basis ** 2, axis=1) >= 1 - 1e-12):
        raise ModelNotEstimableError("HC3 is undefined for observations with unit leverage.")
    if np.linalg.norm(fitted.resid) <= np.finfo(float).eps * n_rows * np.linalg.norm(outcome):
        raise ModelNotEstimableError("The adjusted model has zero residual variance.")
    return fitted.get_robustcov_results(cov_type="HC3", use_t=True)


def adjusted_pair(model: RegressionResults, first: int, second: int, *, paired: bool) -> TestResult:
    """Test an adjusted group difference or the intercept of the paired difference model."""
    weights = np.zeros(model.params.size)
    name = "Paired difference regression (HC3)" if paired else "ANCOVA contrast (HC3)"
    if paired:
        weights[0] = 1
    else:
        if first:
            weights[first] = -1
        weights[second] = 1
    result = model.t_test(weights)
    if float(np.asarray(result.sd).item()) <= 0:
        return TestResult(name, "t", reason="The estimated contrast standard error is zero.")
    return TestResult(name, "t", float(np.asarray(result.tvalue).item()), float(np.asarray(result.pvalue).item()),
                      (float(model.df_resid),), float(np.asarray(result.effect).item()), "Adjusted mean difference",
                      tuple(map(float, result.conf_int()[0])))


def adjusted_omnibus(model: RegressionResults, group_count: int) -> TestResult:
    """Test all group coefficients jointly using the HC3 covariance."""
    restrictions = np.eye(model.params.size)[1:group_count]
    covariance = model.cov_params() @ restrictions.T
    if np.linalg.matrix_rank(restrictions @ covariance) < len(restrictions):
        return TestResult("ANCOVA (HC3)", "F", reason="The group contrast covariance is singular.")
    result = model.f_test(restrictions)
    return TestResult("ANCOVA (HC3)", "F", float(result.fvalue), float(result.pvalue),
                      (float(result.df_num), float(result.df_denom)))
