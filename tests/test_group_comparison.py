"""Verify independent and paired group comparisons with deterministic samples.

Relevant Classes and Functions:
- PlotStatisticsTests: Verifies the diagnostic preview, pairing and inference.
- PlotCovariateTests: Verifies participant TSV validation and adjusted contrasts.

Component Hierarchy:
- test_group_comparison
  - PlotStatisticsTests: test_preview_informs_and_preserves_choice_for_between_subjects,
    test_pairs_by_id_and_excludes_missing_or_nonfinite_subjects, test_welch_global_uses_benjamini_hochberg_for_all_pairs,
    test_nonsignificant_global_tests_skip_post_hoc, test_repeated_measures_global_corrects_degrees_of_freedom,
    test_kruskal_wallis_with_mann_whitney_post_hoc, test_rejects_non_scalar_and_non_independent_inputs,
    test_unavailable_tests_still_report_effective_samples.

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.group_comparison: Prepares diagnostics and runs the selected analysis.
- medusa_analyzer.backend.experiments.participant_covariates: Reads and validates the input TSV.
"""

from __future__ import annotations

import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
from scipy import stats

from medusa_analyzer.backend.experiments.group_comparison import analyze_plot_statistics, prepare_plot_statistics
from medusa_analyzer.backend.experiments.participant_covariates import (
    Covariate, ParticipantsFileRequiredError, read_participants_tsv,
)


def _data(mode: str, *groups: dict[str, float]) -> SimpleNamespace:
    """Build the structural equivalent of prepared scalar feature observations."""
    return SimpleNamespace(
        analysis_mode=mode, observation_unit="subject", feature_id="mean", band_id="alpha",
        groups=[SimpleNamespace(group_id=str(index), name=f"Group {index}", observations=[
            SimpleNamespace(id=subject, values=np.asarray(value)) for subject, value in group.items()
        ]) for index, group in enumerate(groups, 1)],
    )


def _subjects(values: list[float], start: int = 1) -> dict[str, float]:
    """Index values by zero-padded IDs that must survive the participant join."""
    return {f"sub-{index:03}": value for index, value in enumerate(values, start)}


def _write_tsv(path: Path, text: str) -> Path:
    """Write a temporary UTF-8 table and return its path."""
    path.write_text(text, encoding="utf-8-sig")
    return path


class PlotStatisticsTests(unittest.TestCase):
    """Exercise the two-stage analysis with no frontend imports."""

    def test_preview_informs_and_preserves_choice_for_between_subjects(self):
        """Show a small normality p-value before running either explicitly chosen test."""
        first = [0, 0, 0, 0, 10]
        second = [11, 12, 13, 14, 15]
        data = _data("between", _subjects(first), _subjects(second, 11))
        preview = prepare_plot_statistics(data)

        self.assertEqual(preview.available_methods, ("means", "ranks"))
        self.assertEqual([group.n for group in preview.groups], [5, 5])
        diagnostic = preview.diagnostics[0]
        expected = stats.shapiro(first)
        self.assertEqual(diagnostic.name, "Shapiro–Wilk")
        self.assertAlmostEqual(diagnostic.statistic, expected.statistic)
        self.assertAlmostEqual(diagnostic.p_value, expected.pvalue)
        self.assertLess(diagnostic.p_value, .05)
        self.assertAlmostEqual(preview.diagnostics[-1].p_value, stats.levene(first, second, center="median").pvalue)

        mean = analyze_plot_statistics(preview, "means")
        expected = stats.ttest_ind(second, first, equal_var=False)
        self.assertEqual(mean.primary.name, "Welch t-test")
        self.assertAlmostEqual(mean.primary.statistic, expected.statistic)
        self.assertAlmostEqual(mean.primary.p_value, expected.pvalue)
        self.assertAlmostEqual(mean.primary.effect, 11)
        np.testing.assert_allclose(mean.primary.confidence_interval, expected.confidence_interval())
        self.assertIn("pointwise 95% CI", mean.text)
        self.assertIn("Group 2 (2) minus Group 1 (1)", mean.text)

        rank = analyze_plot_statistics(preview, "ranks")
        self.assertEqual(rank.primary.name, "Mann–Whitney U test")
        self.assertEqual(rank.primary.statistic, 25)
        self.assertEqual(rank.primary.effect, 1)
        self.assertIsNone(rank.primary.confidence_interval)
        self.assertIn("Shapiro–Wilk", rank.text)

    def test_pairs_by_id_and_excludes_missing_or_nonfinite_subjects(self):
        """Retain the same sorted subject IDs despite shuffled and incomplete input."""
        first = _subjects([5, 15, 25, 35, 45, 55, 65])
        second = dict(reversed(list(_subjects([6, 17, 28, 39, 50, 61]).items())))
        second["sub-008"] = float("nan")
        data = _data("within", first, second)
        preview = prepare_plot_statistics(data, expected_subjects={"1": ["sub-009"], "2": ["sub-009"]})

        expected_ids = tuple(list(first)[:6])
        self.assertEqual([sample.subject_ids for sample in preview.groups], [expected_ids, expected_ids])
        self.assertEqual(preview.diagnostics[0].sample_sizes, (6,))
        self.assertAlmostEqual(preview.diagnostics[0].statistic, stats.shapiro(np.arange(1, 7)).statistic)
        self.assertEqual({(item.subject_id, item.group_id, item.reason) for item in preview.exclusions}, {
            ("sub-007", "2", "No prepared observation."), ("sub-008", "1", "No prepared observation."),
            ("sub-008", "2", "Non-finite observation."), ("sub-009", "1", "No prepared observation."),
            ("sub-009", "2", "No prepared observation."),
        })

        mean = analyze_plot_statistics(preview, "means")
        self.assertEqual(mean.primary.name, "Paired t-test")
        self.assertAlmostEqual(mean.primary.effect, 3.5)
        self.assertAlmostEqual(mean.primary.statistic, 3.5 / math.sqrt(3.5 / 6))
        rank = analyze_plot_statistics(preview, "ranks")
        self.assertEqual(rank.primary.name, "Wilcoxon signed-rank test")
        self.assertEqual(rank.primary.nonzero_pairs, 6)
        self.assertAlmostEqual(rank.primary.p_value, 2 / 64)
        self.assertIn("sub-008 (Group 2 (2)): Non-finite observation.", rank.text)

    def test_welch_global_uses_benjamini_hochberg_for_all_pairs(self):
        """Report all planned pairs with raw and BH-adjusted p-values after a significant global test."""
        preview = prepare_plot_statistics(_data("between", _subjects([0, 1, 2, 4, 9]),
                                                   _subjects([4, 6, 7, 9, 10], 11),
                                                   _subjects([18, 19, 20, 22, 23], 21)))
        report = analyze_plot_statistics(preview, "means")
        self.assertEqual(report.primary.name, "Welch ANOVA")
        self.assertLess(report.primary.p_value, .05)
        self.assertEqual([(pair.first_group, pair.second_group) for pair in report.pairwise],
                         [("1", "2"), ("1", "3"), ("2", "3")])

        ordered = sorted(report.pairwise, key=lambda pair: pair.test.p_value)
        p1, p2, p3 = (pair.test.p_value for pair in ordered)
        np.testing.assert_allclose([pair.p_adjusted for pair in ordered],
                                   [min(3 * p1, 1.5 * p2, p3), min(1.5 * p2, p3), p3])
        self.assertIn("Benjamini–Hochberg adjusted p", report.text)

    def test_nonsignificant_global_tests_skip_post_hoc(self):
        """Skip the post hoc family for both between and within samples with equal centers."""
        between = _data("between", _subjects([0, 2, 4, 6, 8]), _subjects([1, 3, 5, 7, 4], 11),
                        _subjects([-1, 0, 4, 8, 9], 21))
        within = _data("within", _subjects([0, 2, 4, 6]), _subjects([2, 4, 6, 0]), _subjects([4, 6, 0, 2]))
        for data in (between, within):
            preview = prepare_plot_statistics(data)
            for method in ("means", "ranks"):
                with self.subTest(mode=data.analysis_mode, method=method):
                    report = analyze_plot_statistics(preview, method)
                    self.assertGreaterEqual(report.primary.p_value, .05)
                    self.assertEqual(report.pairwise, ())
                    self.assertIn("Post hoc comparisons were skipped", report.text)

    def test_repeated_measures_global_corrects_degrees_of_freedom(self):
        """Verify the repeated-measures ANOVA and rank global contrast on the same subjects."""
        data = _data("within", _subjects([0, 2, 4, 6, 100]), _subjects([4, 7, 10, 13, -100]),
                     _subjects([10, 10, 16, 16]))
        preview = prepare_plot_statistics(data)
        self.assertEqual([group.n for group in preview.groups], [4, 4, 4])
        self.assertEqual([(item.subject_id, item.group_id) for item in preview.exclusions], [("sub-005", "3")])
        self.assertEqual([item.name for item in preview.diagnostics],
                         ["Shapiro–Wilk", "Shapiro–Wilk", "Greenhouse–Geisser epsilon"])
        epsilon = 121 / 134
        self.assertAlmostEqual(preview.diagnostics[-1].statistic, epsilon)
        mean = analyze_plot_statistics(preview, "means")
        self.assertAlmostEqual(mean.primary.statistic, 903 / 11)
        np.testing.assert_allclose(mean.primary.degrees_of_freedom, [2 * epsilon, 6 * epsilon])
        self.assertEqual([pair.test.name for pair in mean.pairwise], ["Paired t-test"] * 3)

        rank = analyze_plot_statistics(preview, "ranks")
        self.assertEqual(rank.primary.statistic, 8)
        self.assertAlmostEqual(rank.primary.p_value, 1 / 216)
        self.assertEqual([pair.test.name for pair in rank.pairwise], ["Wilcoxon signed-rank test"] * 3)
        self.assertEqual([pair.p_adjusted for pair in rank.pairwise], [.125] * 3)

    def test_kruskal_wallis_with_mann_whitney_post_hoc(self):
        """Use the expected rank statistics and signed effects for separated groups."""
        data = _data("between", _subjects([0, 1, 2, 3, 4]), _subjects([10, 11, 12, 13, 14], 11),
                     _subjects([20, 21, 22, 23, 24], 21))
        report = analyze_plot_statistics(prepare_plot_statistics(data), "ranks")
        self.assertEqual(report.primary.name, "Kruskal–Wallis test")
        self.assertAlmostEqual(report.primary.statistic, 12.5)
        for pair in report.pairwise:
            self.assertEqual(pair.test.name, "Mann–Whitney U test")
            self.assertAlmostEqual(pair.p_adjusted, 2 / 252)
            self.assertEqual(pair.test.effect, 1)

    def test_rejects_non_scalar_and_non_independent_inputs(self):
        """Reject inputs that would silently change the unit of analysis."""
        shared = _data("between", _subjects([1, 2]), _subjects([3, 4]))
        with self.assertRaisesRegex(ValueError, "Independent groups share subjects"):
            prepare_plot_statistics(shared)
        vectors = _data("within", _subjects([[1]]), _subjects([2]))
        with self.assertRaisesRegex(ValueError, "Expected one real scalar"):
            prepare_plot_statistics(vectors)
        duplicate = _data("within", _subjects([1, 2]), _subjects([3, 4]))
        duplicate.groups[0].observations.append(duplicate.groups[0].observations[0])
        with self.assertRaisesRegex(ValueError, "Duplicate prepared observation"):
            prepare_plot_statistics(duplicate)

    def test_unavailable_tests_still_report_effective_samples(self):
        """Return actionable diagnostics when the subjects have no complete pairs."""
        preview = prepare_plot_statistics(_data("within", _subjects([0]), _subjects([1], 11)))
        report = analyze_plot_statistics(preview, "means")
        self.assertEqual([group.n for group in preview.groups], [0, 0])
        self.assertIsNone(report.primary.p_value)
        self.assertIn("At least two observations", report.text)


class PlotCovariateTests(unittest.TestCase):
    """Exercise covariate validation, complete cases and adjusted models."""

    def test_resolve_and_validate_participants_tsv(self):
        """Use the parent of the active derivatives folder or a validated explicit override."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            derivatives = root / "derivatives"
            derivatives.mkdir()
            with self.assertRaises(ParticipantsFileRequiredError) as missing:
                read_participants_tsv(derivatives)
            self.assertEqual(missing.exception.expected_path, root / "participants.tsv")
            tsv = _write_tsv(root / "participants.tsv", "participant_id\tage\nsub-001\t35\n")
            other = _write_tsv(root / "chosen.tsv", "participant_id\tage\nsub-01\t21\n")
            self.assertEqual(read_participants_tsv(derivatives).path, tsv)
            self.assertEqual(list(read_participants_tsv(derivatives).rows), ["sub-001"])
            self.assertEqual(list(read_participants_tsv(derivatives, participants_path=other).rows), ["sub-01"])
            invalid = (
                ("id\tage\nsub-001\t34\n", "including participant_id"),
                ("participant_id\tage\tage\n", "unique, nonempty headers"),
                ("participant_id\tage\nsub-001\t34\nsub-001\t35\n", "duplicate participant_id"),
                ("participant_id\tage\n001\t34\n", "invalid participant_id"),
                ("participant_id\tage\nsub-001\n", "expected 2 fields"),
                ('participant_id\tage\nsub-001\t"34\n', "Invalid UTF-8 TSV"),
            )
            for contents, error in invalid:
                with self.subTest(error=error):
                    _write_tsv(other, contents)
                    with self.assertRaisesRegex(ValueError, error):
                        read_participants_tsv(derivatives, participants_path=other)

    def test_adjusted_between_model_and_post_hoc_with_complete_cases(self):
        """Estimate known contrasts while excluding absent and invalid covariates by ID."""
        noise = [0.2, 0.2, -0.4, -0.4, 0.2, 0.2]
        rows = ["participant_id\tage\tsex"]
        groups = []
        for group in range(3):
            group_values = {}
            for index in range(6):
                subject_id = f"sub-{group * 10 + index + 1:03}"
                age = 20 + group * 3 + index
                female = index % 2
                group_values[subject_id] = 5 + .4 * age + 1.5 * female + 3 * group + noise[index]
                rows.append(f"{subject_id}\t{age}\t{'F' if female else 'M'}")
            groups.append(group_values)
        groups[0].update({"sub-091": 91, "sub-092": 92, "sub-093": 93})
        rows.extend(("sub-091\tunknown\tF", "sub-092\t22\tn/a"))
        covariates = (Covariate("age", "numeric"), Covariate("sex", "categorical"))

        with TemporaryDirectory() as directory:
            tsv = _write_tsv(Path(directory) / "participants.tsv", "\n".join(rows))
            preview = prepare_plot_statistics(_data("between", *groups), covariates=covariates, participants_path=tsv)
            with self.assertRaisesRegex(ValueError, "missing covariate columns"):
                prepare_plot_statistics(_data("between", *groups), covariates=(Covariate("site", "categorical"),),
                                        participants_path=tsv)

        self.assertEqual(preview.available_methods, ("means",))
        self.assertEqual(preview.covariate_references, (("age", 25.5), ("sex", "F")))
        self.assertEqual([group.n for group in preview.groups], [6, 6, 6])
        self.assertIn("model residuals", preview.diagnostics[0].target)
        self.assertEqual({item.subject_id: item.reason for item in preview.exclusions}, {
            "sub-091": "Invalid numeric covariate age.", "sub-092": "Missing covariate sex.",
            "sub-093": "Participant is absent from the TSV.",
        })
        with self.assertRaisesRegex(ValueError, "unavailable"):
            analyze_plot_statistics(preview, "ranks")
        report = analyze_plot_statistics(preview, "means")
        self.assertEqual(report.primary.name, "ANCOVA (HC3)")
        self.assertLess(report.primary.p_value, .05)
        np.testing.assert_allclose([pair.test.effect for pair in report.pairwise], [3, 6, 3])
        self.assertTrue(all(pair.test.confidence_interval is not None for pair in report.pairwise))
        self.assertIn("Covariate references: age = 25.5, sex = F", report.text)

    def test_adjusted_within_regression_at_references(self):
        """Regress subject differences on covariates rather than treating conditions as independent."""
        noise = [0.2, 0.2, -0.4, -0.4, 0.2, 0.2, 0, 0]
        rows = ["participant_id\tage\tsex"]
        first = _subjects([10, 12, 9, 12, 15, 16, 14, 15])
        second = {}
        for index, (subject_id, baseline) in enumerate(first.items()):
            age, female = 20 + index, index % 2
            second[subject_id] = baseline + 2.5 + .25 * (age - 22) + 1.2 * female + noise[index]
            rows.append(f"{subject_id}\t{age}\t{'F' if female else 'M'}")
        covariates = (Covariate("age", "numeric", 22), Covariate("sex", "categorical", "M"))
        with TemporaryDirectory() as directory:
            tsv = _write_tsv(Path(directory) / "chosen.tsv", "\n".join(rows))
            preview = prepare_plot_statistics(_data("within", first, dict(reversed(list(second.items())))),
                                              covariates=covariates, participants_path=tsv)
        self.assertIn("difference model residuals", preview.diagnostics[0].target)
        self.assertEqual(preview.diagnostics[1].name, "Koenker–Breusch–Pagan")
        report = analyze_plot_statistics(preview, "means")
        self.assertEqual(report.primary.name, "Paired difference regression (HC3)")
        self.assertAlmostEqual(report.primary.effect, 2.5)
        self.assertLess(report.primary.p_value, .05)
        low, high = report.primary.confidence_interval
        self.assertLess(low, 2.5)
        self.assertGreater(high, 2.5)
        with self.assertRaisesRegex(ValueError, "requires exactly two conditions"):
            prepare_plot_statistics(_data("within", first, second, first), covariates=covariates)


if __name__ == "__main__":
    unittest.main()
