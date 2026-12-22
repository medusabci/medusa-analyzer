import numpy as np
from matplotlib.colors import to_rgb, to_rgba

from ..plot_style import PAPER, GROUP_MARKERS, group_color
from .base_plot import BasePlot, PreparedPlotData


class GraphComparisonPlot(BasePlot):
    """Compare methods within a band. Each marker is a group median with an IQR."""

    def load_data(self, series: dict[str, PreparedPlotData]) -> None:
        self.series = series

    def draw(self, colors=None) -> None:
        self.clear()
        groups = {g.group_id: g for data in self.series.values() for g in data.groups}
        width = 0.8 / max(1, len(groups))
        labelled = set()
        for column, data in enumerate(self.series.values()):
            by_id = {g.group_id: g for g in data.groups}
            for i, (key, group) in enumerate(groups.items()):
                if key not in by_id:
                    continue
                values = [self.prepared_scalar(o.values) for o in by_id[key].observations]
                values = [v for v in values if v is not None]
                if not values:
                    continue
                x = column + (i - (len(groups) - 1) / 2) * width
                color = group.color or group_color(i)
                if self.plot_params.get("show_violins", True) and np.ptp(values) > 0:
                    body = self.ax.violinplot(values, positions=[x], widths=0.88 * width,
                                              showextrema=False)["bodies"][0]
                    body.set_alpha(None)
                    body.set_facecolor(to_rgba(color, 0.28))
                    body.set_edgecolor(tuple(0.68 * np.asarray(to_rgb(color))))
                    body.set_linewidth(0.8)
                    body.set_zorder(1)
                if self.plot_params.get("show_points", True):
                    jitter = np.random.default_rng(i).uniform(-0.3, 0.3, len(values))
                    self.ax.scatter(x + width * jitter, values, s=12, color=color,
                                    edgecolors=PAPER.plot_fg, linewidths=0.3, alpha=0.6, zorder=2)
                low, median, high = np.percentile(values, [25, 50, 75])
                self.ax.vlines(x, low, high, color=PAPER.plot_fg, linewidth=1.3, zorder=3)
                self.ax.plot(x, median, marker=GROUP_MARKERS[i % len(GROUP_MARKERS)],
                             markersize=6, markeredgewidth=0.7, markeredgecolor=PAPER.plot_fg,
                             markerfacecolor=color, linestyle="none", zorder=4,
                             label=group.name if key not in labelled else None)
                labelled.add(key)

        self.ax.set_xticks(range(len(self.series)), list(self.series))
        self.ax.set_xlim(-0.5, len(self.series) - 0.5)
        self.group_order = [group.name for group in groups.values()]
        self.group_legend(loc="center left", bbox_to_anchor=(1, 0.5),
                       fontsize=9, ncol=2 if len(labelled) > 10 else 1)
        self.safe_set_lim("set_ylim", self.plot_params.get("ylim"))
        self.style_publication_axes()
        self.save_limits()
