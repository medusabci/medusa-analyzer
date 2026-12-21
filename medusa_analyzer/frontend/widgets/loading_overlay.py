"""Reusable busy indicator for asynchronous operations."""

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class Spinner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 44)
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._advance)

    def _advance(self):
        self.angle = (self.angle + 12) % 360
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start(32)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        painter.setPen(QPen(QColor("#503340"), 4))
        painter.drawEllipse(ring)
        pen = QPen(QColor("#FF8FAE"), 4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(ring, -16 * self.angle, 16 * 105)


class LoadingOverlay(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("loadingOverlay")
        self.setCursor(Qt.CursorShape.BusyCursor)
        panel = QFrame()
        panel.setProperty("role", "loading-panel")
        content = QVBoxLayout(panel)
        content.setContentsMargins(36, 24, 36, 24)
        content.setSpacing(14)
        self.spinner = Spinner()
        self.message = QLabel()
        self.message.setObjectName("panelTitle")
        self.message.setStyleSheet("background: transparent;")
        content.addWidget(self.spinner, alignment=Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.message, alignment=Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addWidget(panel, alignment=Qt.AlignmentFlag.AlignCenter)
        self.hide()
        parent.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return super().eventFilter(watched, event)

    def start(self, message):
        self.message.setText(message)
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
