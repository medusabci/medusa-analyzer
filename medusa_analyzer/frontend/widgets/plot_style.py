"""MEDUSA publication settings and stable group colors for scientific plots."""

from contextlib import contextmanager

import medusa_style as ms


# These canvases preview the exported figure, including user-selected colors.
# Keep paper light even when the surrounding workflow switches themes.
PAPER = ms.LIGHT


@contextmanager
def publication_style():
    from matplotlib import rc_context

    settings = ms.mpl.rcparams(theme=PAPER)
    settings["axes.grid"] = False  # Each plot selects its own grid axes.
    with rc_context(settings):
        yield


# Okabe-Ito, followed by additional tones for the remaining 12 groups.
GROUP_COLORS = (
    "#0072B2", "#D55E00", "#009E73", "#CC79A7",
    "#E69F00", "#56B4E9", "#000000", "#F0E442",
    "#684595", "#82522D", "#28777F", "#933B70",
    "#84933C", "#344977", "#CB8971", "#737373",
    "#957BC2", "#91C9AE", "#8F6100", "#527FA0",
)

GROUP_MARKERS = ("o", "^", "s", "D", "v", "P", "X", "h", "<", ">")


def group_color(index):
    return GROUP_COLORS[index % len(GROUP_COLORS)]
