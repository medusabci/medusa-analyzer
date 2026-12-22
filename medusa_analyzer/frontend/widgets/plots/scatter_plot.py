from __future__ import annotations

import os
import re

import numpy as np
import scipy.io
from ..plot_style import PAPER, GROUP_MARKERS, group_color
from .base_plot import BasePlot

class ScatterPlot(BasePlot):
    """
    Scatter plot:
    X = selected secondary parameter
    Y = tab parameter
    One point per subject, colored by group
    """

    def __init__(self, ax, plot_params=None, tabs_widget=None):
        super().__init__(ax, plot_params, tabs_widget)
        self._points = {}  # group -> (x_vals, y_vals)

    def load_data(self, filtered_files_y: dict[str, list[str]], filtered_files_x: dict[str, list[str]],
        selected_channels: list[int]) -> None:

        self._points.clear()
        for group, files_y in filtered_files_y.items():
            files_x = filtered_files_x.get(group, [])
            if not files_x:
                continue

            subject_points = {}
            files_x_map = {self._base_name(filepath): filepath for filepath in files_x}

            for filepath_y in files_y:
                key = self._base_name(filepath_y)
                filepath_x = files_x_map.get(key)
                if filepath_x is None:
                    continue

                y_value = self._load_scalar(filepath_y, selected_channels)
                x_value = self._load_scalar(filepath_x, selected_channels)
                if x_value is None or y_value is None:
                    continue

                subject_id = self.extract_subject_id(filepath_y)
                subject_points.setdefault(subject_id, []).append((x_value, y_value))

            if not subject_points:
                continue

            x_vals = []
            y_vals = []
            for points in subject_points.values():
                points_arr = np.asarray(points, dtype=float)
                if points_arr.ndim != 2 or points_arr.shape[1] != 2:
                    continue

                x_vals.append(np.mean(points_arr[:, 0]))
                y_vals.append(np.mean(points_arr[:, 1]))

            if x_vals and y_vals:
                self._points[group] = (np.asarray(x_vals), np.asarray(y_vals))

    def load_prepared_data(self, prepared_y, prepared_x) -> None:
        self.group_order = [group.name for group in prepared_y.groups]
        self._points.clear()
        x_groups = {getattr(group, "group_id", ""): group for group in getattr(prepared_x, "groups", [])}

        for y_group in getattr(prepared_y, "groups", []):
            x_group = x_groups.get(getattr(y_group, "group_id", ""))
            if x_group is None:
                continue

            x_by_observation = {}
            for observation in getattr(x_group, "observations", []):
                scalar = self.prepared_scalar(getattr(observation, "values", None))
                if scalar is not None:
                    x_by_observation[getattr(observation, "id", "")] = scalar

            x_vals = []
            y_vals = []
            for observation in getattr(y_group, "observations", []):
                observation_id = getattr(observation, "id", "")
                y_value = self.prepared_scalar(getattr(observation, "values", None))
                x_value = x_by_observation.get(observation_id)
                if x_value is None or y_value is None:
                    continue
                x_vals.append(x_value)
                y_vals.append(y_value)

            if x_vals and y_vals:
                self._points[getattr(y_group, "name", getattr(y_group, "group_id", "Group"))] = (
                    np.asarray(x_vals, dtype=float),
                    np.asarray(y_vals, dtype=float),
                )

    def draw(self, colors: dict[str, str] | None = None) -> None:
        self.clear()

        if not self._points:
            print("[WARN] No scatter data to plot.")
            return

        size = self.plot_params.get("marker_size", 30)
        alpha = self.plot_params.get("alpha", 0.8)
        order = {group: i for i, group in enumerate(self.group_order or colors or self._points)}
        for i, (group, (x_values, y_values)) in enumerate(self._points.items()):
            index = order.get(group, i)
            color = (colors or {}).get(group) or group_color(index)
            hollow = index >= len(GROUP_MARKERS)
            self.ax.scatter(x_values, y_values, s=size, alpha=alpha, label=group,
                            marker=GROUP_MARKERS[index % len(GROUP_MARKERS)],
                            facecolors="none" if hollow else color,
                            edgecolors=color if hollow else PAPER.plot_fg,
                            linewidths=1.1 if hollow else 0.45, zorder=3)

        if self.plot_params.get("show_line", False):
            x = np.concatenate([values[0] for values in self._points.values()])
            y = np.concatenate([values[1] for values in self._points.values()])
            if np.ptp(x) > 0:
                centered = x - x.mean()
                slope = centered @ (y - y.mean()) / (centered @ centered)
                endpoints = np.array([x.min(), x.max()])
                self.ax.plot(endpoints, y.mean() + slope * (endpoints - x.mean()),
                             linewidth=1.1, color=PAPER.plot_fg, zorder=2)

        self.ax.margins(x=0.06, y=0.09)
        if len(order) > 1:
            self.group_legend(missing="no paired data", loc="center left", bbox_to_anchor=(1, 0.5),
                           fontsize=max(6, self.plot_params.get("font_size", 10) - 1),
                           handlelength=1, handletextpad=0.5, ncol=1 if len(order) <= 10 else 2)
        self.safe_set_lim("set_xlim", self.plot_params.get("xlim"))
        self.safe_set_lim("set_ylim", self.plot_params.get("ylim"))
        self.style_publication_axes()
        self.save_limits()

    # ---------- helpers ----------

    def _load_scalar(self, filepath: str, selected_channels: list[int]) -> float | None:
        try:
            mat = scipy.io.loadmat(filepath, squeeze_me=True, struct_as_record=False)
        except Exception:
            return None

        data = None
        for key in ("param", "vector", "values", "valores"):
            if key in mat:
                data = np.asarray(mat[key]).squeeze()
                break
        if data is None:
            return None

        data = self.normalize_data(data)
        if data is None:
            return None

        if selected_channels:
            try:
                data = data[selected_channels]
            except Exception:
                return None

        return float(np.mean(data))

    def _base_name(self, filepath: str) -> str:
        name = os.path.basename(filepath)
        name = re.sub(r"_param-[^_]+", "", name) # remove param info
        name = re.sub(r"_band-[^_]+", "", name) # remove band info
        return name
