from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

import matplotlib.colors as mcolors
import numpy as np
import scipy.io

from ..plot_style import PAPER, group_color
from .base_plot import BasePlot

if TYPE_CHECKING:
    from medusa_analyzer.backend.experiments.group_comparison import StatisticsReport


def _comparison_p_values(report: StatisticsReport) -> Iterator[tuple[str, str, float | None]]:
    """Yield the direct contrast or the adjusted p-values of reported post hoc pairs."""
    groups = report.preview.groups
    if len(groups) == 2:
        yield groups[0].group_id, groups[1].group_id, report.primary.p_value
    else:
        for pair in report.pairwise:
            yield pair.first_group, pair.second_group, pair.p_adjusted


class ViolinPlot(BasePlot):
    """
    Violin plot for per-group distributions.
    """

    def __init__(self, ax, plot_params=None, tabs_widget=None):
        super().__init__(ax, plot_params, tabs_widget)
        self._group_values = {}
        self._group_positions: dict[str, int] = {}

    def load_data(self, filtered_files: dict[str, list[str]], selected_channels: list[int]) -> None:
        self.group_order = list(filtered_files)
        self._group_values.clear()
        self._group_positions.clear()

        for group_name, file_list in filtered_files.items():
            subject_values = []

            for filepath in file_list:
                try:
                    mat = scipy.io.loadmat(filepath, squeeze_me=True, struct_as_record=False)
                except Exception as error:
                    print(f"[ERROR] Cannot load {filepath}: {error}")
                    continue

                data = None
                for key in ("data", "vector", "values", "valores", "param"):
                    if key in mat:
                        data = np.asarray(mat[key]).squeeze()
                        break

                if data is None:
                    for value in mat.values():
                        if isinstance(value, np.ndarray) and value.ndim == 1:
                            data = value
                            break

                if data is None:
                    continue

                data = self.normalize_data(data)
                max_idx = data.shape[0] - 1
                valid_channels = [channel for channel in selected_channels if 0 <= channel <= max_idx] or [0]

                value = np.mean(data[valid_channels])
                subject_id = self.extract_subject_id(filepath)
                subject_values.append((subject_id, value))

            if subject_values:
                values = self.aggregate_subject_data(subject_values)
                if values.size > 0:
                    self._group_values[group_name] = values

        current_tab = self.current_tab()
        if current_tab is not None and not hasattr(current_tab, "statistics"):
            self.prepare_stats_data(current_tab)

    def load_prepared_data(self, prepared_data) -> None:
        self.group_order = [group.name for group in prepared_data.groups]
        self._group_values.clear()
        self._group_positions.clear()

        for position, group in enumerate(prepared_data.groups):
            values = []
            for observation in getattr(group, "observations", []):
                value = self.prepared_scalar(getattr(observation, "values", None))
                if value is not None:
                    values.append(value)

            if values:
                self._group_values[group.name] = np.asarray(values, dtype=float)
                self._group_positions[group.group_id] = position

        current_tab = self.current_tab()
        if current_tab is not None and not hasattr(current_tab, "statistics"):
            self.prepare_stats_data(current_tab)

    def draw(self, colors: dict[str, str] | None = None, *, report: StatisticsReport | None = None) -> None:
        """Draw the distributions and mark significant pairs from an optional report."""
        self.clear()

        if not self._group_values:
            print("[WARN] No ViolinPlot data to plot.")
            return

        group_order = self.group_order or list(self._group_values)
        opacity = self.plot_params.get("violin_transparency", 0.32)
        strip = self.plot_params.get("plot_strip", True)
        box = self.plot_params.get("plot_boxplot", True)
        median = self.plot_params.get("plot_median_line", True)
        order = {group: i for i, group in enumerate(colors or group_order)}
        for i, group in enumerate(group_order):
            if group not in self._group_values:
                self.ax.text(i, 0.5, "No data", transform=self.ax.get_xaxis_transform(),
                             ha="center", va="center", color=PAPER.text_secondary, fontsize=9)
                continue
            values = np.asarray(self._group_values[group])
            color = (colors or {}).get(group) or group_color(order.get(group, i))
            edge = tuple(0.68 * np.asarray(mcolors.to_rgb(color)))
            # Separate density, quartiles and raw observations to avoid occlusion.
            if np.ptp(values) > 0:
                center = i - 0.09 if strip else i
                body = self.ax.violinplot(values, positions=[center], widths=0.72,
                                          showextrema=False)["bodies"][0]
                if strip:
                    vertices = body.get_paths()[0].vertices
                    vertices[:, 0] = np.minimum(vertices[:, 0], center)
                body.set_alpha(None)
                body.set_facecolor(mcolors.to_rgba(color, opacity))
                body.set_edgecolor(edge)
                body.set_linewidth(0.9)
            elif not strip and not box:
                self.ax.plot(i, values[0], "o", color=color, markeredgecolor=edge)

            if strip:
                jitter = np.random.default_rng(i).uniform(0.12, 0.39, values.size)
                self.ax.scatter(i + jitter, values, s=16, facecolors=color, edgecolors=PAPER.plot_fg,
                                linewidths=0.35, alpha=0.8, zorder=3)
            if box:
                self.ax.boxplot(values, positions=[i], widths=0.105, patch_artist=True,
                                manage_ticks=False, showfliers=not strip, zorder=4,
                                boxprops={"facecolor": PAPER.plot_bg, "edgecolor": PAPER.plot_fg, "linewidth": 0.8},
                                medianprops={"color": PAPER.plot_fg, "linewidth": 1.4, "visible": median},
                                whiskerprops={"color": PAPER.plot_fg, "linewidth": 0.8},
                                capprops={"color": color, "linewidth": 1.2},
                                flierprops={"markersize": 3, "markeredgecolor": edge})
            elif median:
                self.ax.hlines(np.median(values), i - 0.25, i, color=PAPER.plot_fg, linewidth=1.4, zorder=5)
            if self.plot_params.get("plot_mean_line", False):
                self.ax.hlines(np.mean(values), i - 0.25, i + 0.07, color=PAPER.plot_fg,
                               linestyles="--", linewidth=1, zorder=5)

        self.ax.set_xticks(range(len(group_order)), group_order)
        self.ax.set_xlim(-0.56, len(group_order) - 0.44)
        if len(group_order) > 6 or max(map(len, group_order)) > 18:
            self.ax.set_xticklabels(group_order, rotation=55, ha="right", rotation_mode="anchor")

        if self.plot_params.get("plot_stats", False) and report is not None:
            self._draw_comparisons(report)
        self.safe_set_lim("set_ylim", self.plot_params.get("ylim"))
        self.style_publication_axes()
        self.save_limits()

    @staticmethod
    def significance_thresholds(plot_params: dict) -> tuple[float, float] | None:
        """Return the one- and two-asterisk thresholds if they are in valid order."""
        one_star = plot_params.get("stats_one_star_p", 0.05)
        two_stars = plot_params.get("stats_two_star_p", 0.01)
        return (one_star, two_stars) if 0 < two_stars < one_star < 1 else None

    def _draw_comparisons(self, report: StatisticsReport) -> None:
        """Stack horizontal significance lines above the plotted observations."""
        thresholds = self.significance_thresholds(self.plot_params)
        if thresholds is None:
            return
        one_star, two_stars = thresholds

        marks = []
        positions = self._group_positions
        for first, second, p in _comparison_p_values(report):
            if p is None or not 0 <= p < one_star or first not in positions or second not in positions:
                continue
            left, right = sorted((positions[first], positions[second]))
            marks.append((left, right, "**" if p < two_stars else "*"))
        if not marks:
            return

        # Matplotlib provides a nonzero span even when every observation is constant.
        lower, upper = self.ax.get_ylim()
        step = 0.10 * (upper - lower)
        data_top = max(float(values.max()) for values in self._group_values.values())
        for level, (left, right, label) in enumerate(sorted(marks, key=lambda mark: mark[1] - mark[0]), 1):
            height = data_top + step * level
            self.ax.plot([left, right], [height, height], color=PAPER.plot_fg, linewidth=1.2)
            self.ax.text((left + right) / 2, height + 0.12 * step, label, ha="center", va="bottom",
                         color=PAPER.plot_fg, fontsize=12, clip_on=True)
        self.ax.set_ylim(lower, height + step)

    def prepare_stats_data(self, current_tab) -> None:
        groups = []
        data = []
        for group_name, values in self._group_values.items():
            data.extend(values)
            groups.extend([group_name] * len(values))

        current_tab.statistics = {}
        current_tab.statistics["data"] = data
        current_tab.statistics["groups"] = groups
