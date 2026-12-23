"""Static dashboard illustrations. All traces and plots use synthetic data.

The drawings share a 240 by 120 coordinate system.
Qt paints the vectors at the display resolution using the current MEDUSA palette.
"""

from functools import lru_cache
from math import ceil, cos, exp, sin, tau

import medusa_style as ms
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import QFrame


_DOT_GRID = QPolygonF([QPointF(x, y) for y in range(12, 120, 12) for x in range(12, 240, 12)])


@lru_cache(maxsize=8)
def _signal_layer(draw, theme, scale):
    """Cache stationary traces at their effective resolution, including the magnifier."""
    layer = QImage(ceil(240 * scale), ceil(120 * scale), QImage.Format.Format_ARGB32_Premultiplied)
    layer.setDevicePixelRatio(scale)
    layer.fill(Qt.GlobalColor.transparent)
    with QPainter(layer) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(painter, theme)
    return layer


def _ink(color, opacity=1.0):
    ink = QColor(color)
    ink.setAlphaF(opacity)
    return ink


def _pen(color, width=1.0, opacity=1.0):
    pen = QPen(_ink(color, opacity), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _line(p, x1, y1, x2, y2):
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _dot(p, x, y, radius, color, opacity=1.0):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_ink(color, opacity))
    p.drawEllipse(QPointF(x, y), radius, radius)


def _glow(p, x, y, radius, color, opacity):
    light = QRadialGradient(x, y, radius)
    light.setColorAt(0, _ink(color, opacity))
    light.setColorAt(1, _ink(color, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(light)
    p.drawEllipse(QPointF(x, y), radius, radius)


def _label(p, x, y, text, color, size=10):
    font = p.font()
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.DemiBold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(QRectF(x - 30, y - 10, 60, 20), Qt.AlignmentFlag.AlignCenter, text)


def _curves(start, *segments):
    path = QPainterPath(QPointF(*start))
    for segment in segments:
        path.cubicTo(*segment)
    return path


# Lateral view, with the cerebellum and brainstem behind the cortex.
_CORTEX = _curves(
    (48, 69), (38, 63, 41, 46, 50, 42), (50, 33, 56, 27, 66, 26),
    (72, 15, 83, 16, 89, 15), (99, 6, 111, 10, 116, 10),
    (127, 6, 140, 11, 144, 15), (155, 13, 165, 21, 169, 26),
    (180, 27, 186, 36, 187, 42), (200, 49, 201, 60, 197, 66),
    (201, 75, 193, 84, 184, 83), (177, 89, 166, 83, 160, 82),
    (149, 78, 142, 84, 133, 86), (122, 94, 103, 93, 98, 91),
    (88, 95, 78, 88, 78, 79), (66, 82, 50, 81, 48, 69),
)
_FOLDS = (
    _curves((48, 69), (54, 60, 63, 67, 68, 59), (74, 52, 65, 48, 70, 42)),
    _curves((50, 42), (64, 41, 55, 55, 62, 54)),
    _curves((66, 26), (82, 24, 77, 36, 88, 33), (97, 30, 94, 23, 101, 22)),
    _curves((89, 15), (85, 19, 86, 24, 89, 25)),
    _curves((78, 79), (86, 59, 99, 67, 109, 55), (116, 45, 136, 55, 142, 39)),
    _curves((80, 48), (94, 46, 88, 58, 103, 59)),
    _curves((116, 10), (124, 26, 105, 23, 110, 37), (111, 42, 105, 44, 99, 41)),
    _curves((144, 15), (144, 31, 120, 23, 125, 42)),
    _curves((169, 26), (151, 24, 159, 41, 145, 33)),
    _curves((187, 42), (173, 41, 172, 49, 165, 51), (154, 54, 157, 44, 148, 50)),
    _curves((197, 66), (182, 69, 185, 56, 177, 58)),
    _curves((160, 82), (154, 68, 176, 75, 172, 65)),
    _curves((133, 86), (128, 77, 148, 71, 142, 63)),
    _curves((98, 91), (97, 78, 118, 86, 117, 73)),
    _curves((94, 75), (103, 66, 116, 72, 121, 62), (125, 56, 135, 62, 136, 57)),
)
_NODES = ((56, 54), (76, 33), (83, 68), (102, 47), (110, 22), (109, 80),
          (131, 57), (143, 28), (149, 72), (166, 47), (181, 66))
_LINKS = ((0, 1), (0, 2), (0, 3), (1, 3), (1, 4), (2, 3), (2, 5), (2, 6),
          (3, 4), (3, 6), (4, 7), (4, 6), (5, 6), (5, 8), (6, 7), (6, 8),
          (6, 9), (7, 9), (8, 9), (8, 10), (9, 10))


def _eeg(p, theme):
    blue, teal = theme.accent_primary, theme.accent_secondary
    _glow(p, 120, 54, 100, blue, .16)
    # EEG traces flank the two ends of the network.
    p.setPen(_pen(teal, 1.4, .75))
    for start in (6, 198):
        wave = QPolygonF()
        for i in range(37):
            a = .44 * i
            amplitude = 1 + 11 * sin(i * tau / 72) ** 4
            wave.append(QPointF(start + i, 59 + amplitude * (sin(a) + .42 * sin(2 * a))))
        p.drawPolyline(wave)

    p.setBrush(_ink(blue, .12))
    p.setPen(_pen(blue, 1.5, .85))
    p.drawPath(_curves((112, 82), (124, 88, 125, 103, 133, 111),
                       (136, 112, 139, 110, 141, 109), (135, 93, 144, 87, 149, 80)))
    p.drawPath(_curves((131, 82), (131, 100, 147, 106, 164, 100),
                       (177, 97, 183, 90, 182, 77)))
    p.setPen(_pen(blue, 1.1, .6))
    for i in range(3):
        p.drawPath(_curves((137 + i * 4, 87 + i * 4),
                           (151, 91 + i * 4, 166, 86 + i * 5, 176 - i * 2, 82 + i * 4)))
    p.setBrush(QColor(theme.plot_bg))
    p.setPen(_pen(blue, 1.8))
    p.drawPath(_CORTEX)
    p.fillPath(_CORTEX, _ink(blue, .11))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen(blue, 1.35, .63))
    for fold in _FOLDS:
        p.drawPath(fold)

    for i, (src, dst) in enumerate(_LINKS):
        x, y = _NODES[src]
        u, v = _NODES[dst]
        p.setPen(_pen(teal, 1.15, .55))
        _line(p, x, y, u, v)
        if i % 3 == 0:
            t = (.28 * i) % 1
            _dot(p, x + (u - x) * t, y + (v - y) * t, 1.8, theme.plot_fg, sin(tau * t / 2))
    for i, (x, y) in enumerate(_NODES):
        weight = (.5 + .5 * cos(i * 1.4)) ** 3
        _glow(p, x, y, 7 + weight * 7, teal, .3 + .55 * weight)
        _dot(p, x, y, 3.2 + weight, theme.plot_bg)
        _dot(p, x, y, 2.4 + weight, teal)
        _dot(p, x, y, 1.6 * weight, theme.plot_bg)


def _converter(p, theme):
    blue, teal = theme.accent_primary, theme.accent_secondary
    _glow(p, 50, 60, 58, blue, .16)
    _glow(p, 189, 60, 58, teal, .16)
    # Source recording, with a folded page corner.
    page = QPainterPath(QPointF(30, 21))
    page.lineTo(59, 21)
    page.lineTo(76, 38)
    page.lineTo(76, 92)
    page.quadTo(76, 99, 69, 99)
    page.lineTo(30, 99)
    page.quadTo(23, 99, 23, 92)
    page.lineTo(23, 28)
    page.quadTo(23, 21, 30, 21)
    p.setBrush(_ink(blue, .11))
    p.setPen(_pen(blue, 2))
    p.drawPath(page)
    p.setBrush(_ink(blue, .25))
    p.drawPolygon(QPolygonF([QPointF(59, 21), QPointF(59, 38), QPointF(76, 38)]))
    p.setPen(_pen(blue, 1.65))
    p.drawPolyline(QPolygonF([QPointF(31 + j, 55 + (2 + 8 * sin(j * tau / 74) ** 4)
                                        * sin(j * .66)) for j in range(38)]))
    _label(p, 49, 80, "H5", theme.link, 15)

    # Data packets fan out from one recording into three dataset entries.
    for row, positions in enumerate(((.5,), (.88, .38), (.76, .26))):
        path = _curves((77, 60), (112, 60, 110, 30 + row * 27, 154, 48 + row * 9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(blue, 1.25, .38))
        p.drawPath(path)
        for t in positions:
            point = path.pointAtPercent(t)
            color = blue if t < .5 else teal
            _glow(p, point.x(), point.y(), 9, color, .36)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(point.x() - 3, point.y() - 2.5, 6, 5), 1 + t, 1 + t)

    folder = QPainterPath(QPointF(155, 38))
    folder.quadTo(155, 31, 162, 31)
    folder.lineTo(178, 31)
    folder.lineTo(185, 38)
    folder.lineTo(213, 38)
    folder.quadTo(220, 38, 220, 45)
    folder.lineTo(220, 88)
    folder.quadTo(220, 95, 213, 95)
    folder.lineTo(162, 95)
    folder.quadTo(155, 95, 155, 88)
    folder.closeSubpath()
    p.setBrush(_ink(teal, .13))
    p.setPen(_pen(teal, 2))
    p.drawPath(folder)
    _glow(p, 167, 48, 9, teal, .5)
    for i, (width, emphasis) in enumerate(((33, 0), (25, .48), (30, .96))):
        y = 48 + 9 * i
        _dot(p, 167, y, 2, teal)
        p.setPen(_pen(teal, 2.8, .4))
        _line(p, 174, y, 174 + width, y)
        if emphasis:
            p.setPen(_pen(teal, 2.8, emphasis))
            _line(p, 174, y, 174 + width, y)
    _label(p, 187, 80, "BIDS", teal, 14)


def _recording(channel):
    """A fixed signal so the magnifier always shows the same samples as the plot."""
    trace = QPainterPath()
    for x in range(30, 231):
        wave = (4 * sin(x * .38 + channel) + 2.1 * cos(x * .87 - channel)
                + 2.5 * sin(x * .14 + channel * 4) + 1.4 * cos(x * 1.86))
        y = 23 + 25 * channel + wave * (.86 + .33 * sin(x * .13 + channel))
        if x == 30:
            trace.moveTo(x, y)
        else:
            trace.lineTo(x, y)
    return trace


_RECORDINGS = tuple(_recording(i) for i in range(4))


def _draw_channels(p, theme):
    p.setPen(_pen(theme.grid))
    for tick in range(30, 231, 20):
        _line(p, tick, 10, tick, 110)
    for i, trace in enumerate(_RECORDINGS):
        p.setPen(_pen(theme.grid))
        _line(p, 30, 23 + 25 * i, 230, 23 + 25 * i)
        p.setPen(_pen((theme.accent_primary, theme.accent_secondary)[i % 2], 1.35, .9))
        p.drawPath(trace)


def _labelled_channels(p: QPainter, theme) -> None:
    """Draw the shared four-channel recording and its electrode labels."""
    p.drawImage(0, 0, _signal_layer(_draw_channels, theme, p.deviceTransform().m11()))
    for i, name in enumerate(("Fz", "Cz", "Pz", "Oz")):
        _label(p, 15, 23 + i * 25, name, theme.text_secondary)


def _timeplot(p: QPainter, theme) -> None:
    """Show stacked traces with a point event and a shaded time interval."""
    p.fillRect(QRectF(110, 10, 60, 100), _ink(theme.accent_secondary, .17))
    _labelled_channels(p, theme)
    for x, color in ((70, theme.cursor), (110, theme.accent_secondary), (170, theme.accent_secondary)):
        marker = _pen(color, 1.5)
        marker.setStyle(Qt.PenStyle.DashLine)
        p.setPen(marker)
        _line(p, x, 10, x, 110)
        _dot(p, x, 8, 3, color)
    p.setPen(_pen(theme.accent_secondary, 1.5))
    _line(p, 110, 8, 170, 8)


def _explorer(p, theme):
    x, y = 59, 48
    _labelled_channels(p, theme)

    # Clip and scale about the point under the lens, leaving the axes outside.
    lens = QPainterPath()
    lens.addEllipse(QPointF(x, y), 27, 27)
    p.fillPath(lens, QColor(theme.plot_bg))
    p.fillPath(lens, _ink(theme.accent_primary, .12))
    p.save()
    p.setClipPath(lens, Qt.ClipOperation.IntersectClip)
    p.translate(x, y)
    p.scale(1.75, 1.75)
    p.translate(-x, -y)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(0, 0, _signal_layer(_draw_channels, theme, p.deviceTransform().m11()))
    p.setPen(_pen(theme.cursor, .8, .9))
    _line(p, x, y - 16, x, y + 16)
    _dot(p, x, _RECORDINGS[1].elementAt(x - 30).y, 2, theme.cursor)
    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    for color, width in ((theme.plot_bg, 6), (theme.plot_fg, 2.5)):
        p.setPen(_pen(color, width + 4))
        _line(p, x + 20, y + 20, x + 38, y + 38)
        p.setPen(_pen(color, width))
        p.drawPath(lens)


def _features(p, theme):
    blue, teal = theme.accent_primary, theme.accent_secondary
    p.setPen(_pen(theme.grid))
    for y in range(24, 97, 18):
        _line(p, 14, y, 116, y)
        _line(p, 132, y, 227, y)
    p.setPen(_pen(theme.border_strong, 1.15))
    for left, right in ((14, 116), (132, 227)):
        _line(p, left, 16, left, 96)
        _line(p, left, 96, right, 96)

    # Spectrum and the corresponding band powers.
    levels = (38, 30, 57, 41, 16)
    spectrum = QPainterPath()
    for i in range(101):
        power = (levels[0] * exp(-i / 9) + 10 * exp(-((i - 14) / 5) ** 2)
                 + levels[2] * exp(-((i - 26) / 5.3) ** 2)
                 + levels[3] * exp(-((i - 55) / 10) ** 2)
                 + levels[4] * .6 * exp(-((i - 84) / 7) ** 2))
        y = 90 - power - 1.6 * sin(i * .6) - 1.1 * cos(i * 1.5)
        if i == 0:
            spectrum.moveTo(15, y)
        else:
            spectrum.lineTo(15 + i, y)
    area = QPainterPath(spectrum)
    area.lineTo(115, 95)
    area.lineTo(15, 95)
    fill = QLinearGradient(0, 20, 0, 97)
    fill.setColorAt(0, _ink(blue, .5))
    fill.setColorAt(1, _ink(blue, .05))
    p.fillPath(area, fill)
    p.setPen(_pen(blue, 1.9))
    p.drawPath(spectrum)
    peak = spectrum.elementAt(26)
    _glow(p, peak.x, peak.y, 12, teal, .5)
    _dot(p, peak.x, peak.y, 3.4, teal)
    _label(p, 17, 107, "0", theme.text_secondary)
    _label(p, 101, 107, "40 Hz", theme.text_secondary)

    for i, (band, height) in enumerate(zip("δθαβγ", levels)):
        x = 144 + i * 18
        top = 96 - height
        color = teal if i == 2 else blue
        p.setPen(_pen(color, 1.2))
        p.setBrush(_ink(color, .55))
        p.drawRoundedRect(QRectF(x - 5.5, top, 11, height - 1), 2, 2)
        p.setPen(_pen(theme.plot_fg, 1.2))
        _line(p, x, top - 5, x, top + 5)
        _line(p, x - 2.5, top - 5, x + 2.5, top - 5)
        _line(p, x - 2.5, top + 5, x + 2.5, top + 5)
        _label(p, x, 107, band, theme.text_secondary, 11)


def _erp_trace(condition):
    # Zero latency is at x=55, with 30 units per 100 ms. Positive is up.
    samples = []
    for x in range(10, 231):
        t = (x - 55) / 30
        amplitude = (7 * exp(-((t - .5) / .22) ** 2)
                     - (26 - 8 * condition) * exp(-((t - 1) / .28) ** 2)
                     + 12 * exp(-((t - 1.7) / .38) ** 2)
                     - 10 * exp(-((t - 2.2) / .32) ** 2)
                     + (36 - 16 * condition) * exp(-((t - 3 - .23 * condition) / .62) ** 2)
                     - 13 * exp(-((t - 4.3) / .61) ** 2)
                     + 1.5 * sin(t * 9 + condition) + 1.1 * sin(t * 15 - condition))
        samples.append(QPointF(x, 61 - amplitude))
    return QPolygonF(samples)


_ERPS = (_erp_trace(0), _erp_trace(1))


def _erp_outlines(p, theme):
    for trace, color in zip(_ERPS, (theme.accent_primary, theme.accent_secondary)):
        p.setPen(_pen(color, 1.5, .45))
        p.drawPolyline(trace)


def _erp_highlights(p, theme):
    for trace, color in zip(_ERPS, (theme.accent_primary, theme.accent_secondary)):
        p.setPen(_pen(color, 9, .12))
        p.drawPolyline(trace)
        p.setPen(_pen(color, 2.1))
        p.drawPolyline(trace)


def _erp(p, theme):
    p.setPen(_pen(theme.grid))
    for x in range(25, 230, 30):
        _line(p, x, 10, x, 110)
    for y in (21, 41, 81, 101):
        _line(p, 10, y, 230, y)
    p.setPen(_pen(theme.border_strong))
    _line(p, 10, 61, 230, 61)
    onset = _pen(theme.text_secondary, 1.1)
    onset.setStyle(Qt.PenStyle.DashLine)
    p.setPen(onset)
    _line(p, 55, 24, 55, 110)
    _label(p, 55, 13, "0 ms", theme.text_secondary)
    _label(p, 85, 104, "N100", theme.link)
    _label(p, 145, 12, "P300", theme.link)

    # Mark the N100 trough in both condition averages.
    x = 84.25
    scale = p.deviceTransform().m11()
    p.drawImage(0, 0, _signal_layer(_erp_outlines, theme, scale))
    p.save()
    p.setClipRect(QRectF(8, 5, x - 8, 110), Qt.ClipOperation.IntersectClip)
    p.drawImage(0, 0, _signal_layer(_erp_highlights, theme, scale))
    p.restore()
    p.setPen(_pen(theme.cursor, 1.25, .85))
    _line(p, x, 21, x, 95)
    for trace, color in zip(_ERPS, (theme.accent_primary, theme.accent_secondary)):
        y = trace[round(x - 10)].y()
        _dot(p, x, y, 4.3, theme.plot_bg)
        _dot(p, x, y, 3, color)


_SCENES = {"eeg": _eeg, "converter": _converter, "explorer": _explorer,
           "plot_features": _features, "plot_erp": _erp, "timeplot": _timeplot}


class ExperimentPreview(QFrame):
    """A themed illustration. The enclosing card handles input."""

    def __init__(self, experiment_id: str):
        super().__init__()
        self.setObjectName("modulePreview")
        self.setFixedHeight(120)
        self.experiment_id = experiment_id

    @staticmethod
    def supports(experiment_id: str) -> bool:
        return experiment_id in _SCENES

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        theme = ms.current_theme()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            scale = min(self.width() / 240, self.height() / 120)
            painter.scale(scale, scale)
            painter.translate(-120, -60)
            if self.experiment_id in ("eeg", "converter"):
                painter.setPen(_pen(theme.border_strong, 1.6, .48))
                painter.drawPoints(_DOT_GRID)
            _SCENES[self.experiment_id](painter, theme)
