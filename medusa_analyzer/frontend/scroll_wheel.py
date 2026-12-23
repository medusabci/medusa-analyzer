"""Route wheel input over value controls to the surrounding scroll area.

The application installs this event filter once so pages and dialogs share
the same wheel behavior. Open combo box lists handle their own scrolling.

Relevant Classes and Functions:
- ScrollWheelFilter: Forwards wheel events from supported controls to the
  surrounding scroll viewport.

MEDUSA Analyzer Dependencies:
- None
"""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QAbstractScrollArea, QAbstractSpinBox, QComboBox, QSlider, QWidget


class ScrollWheelFilter(QObject):
    """Keep wheel scrolling independent of the focused value control."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Forward wheel events from supported controls to their scroll viewport."""
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, QWidget):
            return False

        control_found = False
        widget = watched
        while widget is not None:
            if isinstance(widget, QAbstractScrollArea):
                if not control_found:
                    return False
                viewport = widget.viewport()
                forwarded = QWheelEvent(
                    viewport.mapFromGlobal(event.globalPosition()), event.globalPosition(),
                    event.pixelDelta(), event.angleDelta(), event.buttons(), event.modifiers(),
                    event.phase(), event.inverted(), event.source(), event.pointingDevice(),
                )
                QApplication.sendEvent(viewport, forwarded)
                return True
            if widget.isWindow():
                break
            if isinstance(widget, (QComboBox, QAbstractSpinBox, QSlider)):
                control_found = True
            widget = widget.parentWidget()
        return False
