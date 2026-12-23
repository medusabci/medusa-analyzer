"""Grouped EEG connectivity views with a common edge selection and color scale."""
from math import ceil, sqrt

import numpy as np
from matplotlib import colormaps
from matplotlib.cm import ScalarMappable
from matplotlib.collections import LineCollection
from matplotlib.colors import Normalize

from ..plot_style import PAPER
from .base_plot import BasePlot, _channel_names, _nanmean_axis, _prepare_grouped_plot_data


def strongest_links(matrix, active, percent):
    """Rank unique finite pairs by magnitude, breaking ties in montage order."""
    i, j = np.triu_indices(len(active), 1)
    weights = matrix[i, j]
    valid = np.flatnonzero(active[i] & active[j] & np.isfinite(weights))
    order = np.argsort(-np.abs(weights[valid]), kind="stable")
    keep = valid[order[:ceil(len(valid) * percent / 100)]]
    result = np.full(matrix.shape, np.nan)
    result[i[keep], j[keep]] = result[j[keep], i[keep]] = weights[keep]
    return result


class ConnectivityPlot(BasePlot):
    views = {"connectivity_heatmap", "connectivity_scalp", "connectivity_circle"}

    def __init__(self, ax, plot_params, view):
        super().__init__(ax, plot_params)
        self.view = view

    def prepare_grouped_data(self, state, feature_id, band_id, selected_channels, data_index=None):
        self.set_channels(_channel_names(state), selected_channels)
        return _prepare_grouped_plot_data(state, feature_id, band_id, selected_channels,
                                          data_index, matrix=True)

    def set_channels(self, labels, selected_channels):
        self.labels = labels
        self.active = np.isin(np.arange(len(labels)), selected_channels)

    @staticmethod
    def group_matrices(data):
        return [(group.name, _nanmean_axis(
            np.stack([obs.values for obs in group.observations]), 0) if group.observations else None)
            for group in data.groups]

    def load_prepared_data(self, data):
        self.load_data(self.group_matrices(data))

    def load_data(self, groups):
        percent = self.plot_params.get("keep_percent", 100)
        self.groups = [(name, strongest_links(matrix, self.active, percent) if matrix is not None else None)
                       for name, matrix in groups]

    def draw(self, colors=None):
        fig = self.ax.figure
        fig.clear()
        count = len(self.groups)
        cols = 3 if count == 3 else ceil(sqrt(count))
        rows = ceil(count / cols)
        if count == 1:
            grid = fig.add_gridspec(1, 2, width_ratios=[1, .045])
        else:
            fig.set_layout_engine("compressed", w_pad=0.04, h_pad=0.04, wspace=0.025, hspace=0.03)
            grid = fig.add_gridspec(rows, cols)
        fig.suptitle(self.plot_params.get("title", ""), fontsize=self.plot_params.get("title_size", 14),
                     fontweight="bold")
        weights = np.concatenate([m[np.isfinite(m)] for _, m in self.groups if m is not None])
        lo, hi = (weights.min(), weights.max()) if weights.size else (0, 1)
        if lo == hi:
            lo, hi = min(0, lo), max(0, hi) or 1
        self.scale = ScalarMappable(Normalize(lo, hi), colormaps[self.plot_params.get("colormap", "viridis")])
        self.font = self.plot_params.get("font_size", 8)
        if count > 1 and self.view == "connectivity_heatmap":
            side = min(fig.get_figwidth() / cols, fig.get_figheight() / rows)
            self.font = min(self.font, max(4, side * 57 / len(self.labels)))
        self.inks = np.where(self.active, PAPER.plot_fg, "#aaaaaa")
        render = {"connectivity_heatmap": self._heatmap, "connectivity_circle": self._circle,
                  "connectivity_scalp": self._scalp}[self.view]
        axes = []
        for k, (name, matrix) in enumerate(self.groups):
            self.ax = fig.add_subplot(grid[k // cols, k % cols])
            axes.append(self.ax)
            if matrix is None:
                self.ax.set_axis_off()
                self.ax.set_box_aspect(1)
                self.ax.text(.5, .5, "No data", ha="center", va="center", color=PAPER.text_secondary)
            else:
                render(matrix)
                if self.view == "connectivity_heatmap":
                    if k % cols and self.groups[k - k % cols][1] is not None:
                        self.ax.tick_params(axis="y", labelleft=False, left=False)
                    if k + cols < count and self.groups[k + cols][1] is not None:
                        self.ax.tick_params(axis="x", labelbottom=False, bottom=False)
            self.ax.set_title(name, fontsize=11, pad=6)
        if weights.size:
            if count == 1:
                fig.colorbar(self.scale, cax=fig.add_subplot(grid[:, -1]))
            else:
                fig.colorbar(self.scale, ax=axes, pad=0.02, fraction=0.045)

    def _heatmap(self, matrix):
        ax = self.ax
        rgba = self.scale.to_rgba(matrix)
        rgba[~np.isfinite(matrix)] = (1, 1, 1, 1)
        rgba[~np.logical_and.outer(self.active, self.active)] = (.86, .86, .86, 1)
        ax.imshow(rgba, interpolation="nearest")
        ticks = np.arange(len(matrix))
        ax.set_xticks(ticks, self.labels, rotation=90, fontsize=self.font)
        ax.set_yticks(ticks, self.labels, fontsize=self.font)
        for x, y, ink in zip(ax.get_xticklabels(), ax.get_yticklabels(), self.inks):
            x.set_color(ink)
            y.set_color(ink)

    def _circle(self, matrix):
        ax = self.ax
        theta = np.pi / 2 - np.arange(len(matrix)) * 2 * np.pi / len(matrix)
        xy = np.column_stack((np.cos(theta), np.sin(theta)))
        i, j = np.where(np.triu(np.isfinite(matrix), 1))
        t = np.linspace(0, 1, 40)[:, None]
        curves = (1 - t)**2 * xy[i, None] + t**2 * xy[j, None]
        ax.add_collection(LineCollection(curves, colors=self.scale.to_rgba(matrix[i, j]), linewidths=1.5))
        ax.scatter(*xy.T, c=self.inks, edgecolors=PAPER.plot_bg, zorder=3)
        for (x, y), label, ink, angle in zip(xy, self.labels, self.inks, theta):
            ax.text(1.06*x, 1.06*y, label, color=ink, fontsize=self.font, va="center",
                    ha="left" if x >= 0 else "right", rotation_mode="anchor",
                    rotation=np.degrees(angle) + (180 if x < 0 else 0))
        ax.set(aspect="equal", xlim=(-1.28, 1.28), ylim=(-1.28, 1.28))
        ax.set_axis_off()

    def _scalp(self, matrix):
        from medusa.core.data import ChannelSet
        from medusa.plots.scalp_connectivity import ConnectivityPlot as KernelConnectivity

        channels = ChannelSet()
        channels.add_unipolar_eeg_channels(self.labels)
        located = np.isfinite(channels.get_positions(types=None)).all(axis=1)
        if not located.all():
            missing = ", ".join(np.asarray(self.labels)[~located])
            raise ValueError(f"No scalp coordinates for {missing}. Use the circular view or heatmap.")
        plot = KernelConnectivity(channels, self.ax, threshold=0, cmap=self.scale.cmap,
                                  clim=self.scale.get_clim(), show_labels=True, label_fontsize=self.font,
                                  head_color=PAPER.plot_fg, sensor_edge_color=PAPER.plot_bg)
        plot.set_data(matrix)
        plot.artists["edges"].set_linewidth(1.5)
        plot.artists["sensors"].set_facecolors(self.inks)
        for label, ink in zip(plot.artists["labels"], self.inks):
            label.set_color(ink)
