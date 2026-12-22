from __future__ import annotations

import itertools

import matplotlib.colors as mcolors
import numpy as np
import scipy.io

from ..plot_style import PAPER, group_color
from .base_plot import BasePlot


class ViolinPlot(BasePlot):
    """
    Violin plot for per-group distributions.
    """

    def __init__(self, ax, plot_params=None, tabs_widget=None):
        super().__init__(ax, plot_params, tabs_widget)
        self._group_values = {}

    def load_data(self, filtered_files: dict[str, list[str]], selected_channels: list[int]) -> None:
        self.group_order = list(filtered_files)
        self._group_values.clear()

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

        for group in getattr(prepared_data, "groups", []):
            values = []
            for observation in getattr(group, "observations", []):
                value = self.prepared_scalar(getattr(observation, "values", None))
                if value is not None:
                    values.append(value)

            if values:
                self._group_values[getattr(group, "name", getattr(group, "group_id", "Group"))] = np.asarray(values,
                    dtype=float)

        current_tab = self.current_tab()
        if current_tab is not None and not hasattr(current_tab, "statistics"):
            self.prepare_stats_data(current_tab)

    def draw(self, colors: dict[str, str] | None = None) -> None:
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

        stats_checkbox = bool(self.plot_params.get("plot_stats", False))
        current_tab = self.current_tab()
        if stats_checkbox and current_tab is not None and hasattr(self.tabs_widget, "controller"):
            if "statistical_results" not in current_tab.statistics:
                self.tabs_widget.controller.stats_report(current_tab, skip_report=True)

            pairs = list(itertools.combinations(self._group_values, 2))
            pairwise_res = current_tab.statistics["statistical_results"]["pairwise"]
            all_values = np.concatenate(list(self._group_values.values()))
            y_max = all_values.max()
            y_range = np.ptp(all_values)
            h_line = y_max + 0.05 * y_range
            step = 0.08 * y_range

            line_count = 0
            for group_a, group_b in pairs:
                result = pairwise_res[(group_a, group_b)]
                p_adj = result["p_values_corr"] if result["p_values_corr"] else result["p_values"]

                if p_adj < 0.05:
                    if p_adj < 0.001:
                        label = "***"
                    elif p_adj < 0.01:
                        label = "**"
                    else:
                        label = "*"

                    x1, x2 = group_order.index(group_a), group_order.index(group_b)
                    curr_h = h_line + (line_count * step)
                    self.ax.plot([x1, x1, x2, x2], [curr_h, curr_h + step * 0.15, curr_h + step * 0.15, curr_h],
                        lw=1.2, c=PAPER.plot_fg)
                    self.ax.text((x1 + x2) * 0.5, curr_h + step * 0.15, label, ha="center", va="bottom",
                        color=PAPER.plot_fg, fontsize=12)
                    line_count += 1

        self.safe_set_lim("set_ylim", self.plot_params.get("ylim"))
        self.style_publication_axes()
        self.save_limits()

    def prepare_stats_data(self, current_tab) -> None:
        groups = []
        data = []
        for group_name, values in self._group_values.items():
            data.extend(values)
            groups.extend([group_name] * len(values))

        current_tab.statistics = {}
        current_tab.statistics["data"] = data
        current_tab.statistics["groups"] = groups
