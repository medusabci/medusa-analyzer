"""Read-only workflow messages that follow live MEDUSA theme changes."""

import medusa_style as ms
from PySide6.QtCore import QEvent
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit


class ProgressLog(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setObjectName("progressLogArea")
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)

    def add_message(self, message: str, role: str = "info") -> None:
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.document().isEmpty():
            cursor.insertBlock()
        fmt = QTextCharFormat()
        if role in ("warning", "error"):
            fmt.setProperty(QTextCharFormat.Property.UserProperty, role)
            fmt.setForeground(QColor(getattr(ms.current_theme(), role)))
        # Ordinary text inherits the editor palette, even after a warning.
        cursor.insertText(str(message), fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() != QEvent.Type.StyleChange or self.document().isEmpty():
            return
        # Each line belongs to one message. Preserve the selection and scroll
        # position by using a separate cursor for existing highlighted lines.
        cursor = QTextCursor(self.document())
        block = self.document().begin()
        while block.isValid():
            if block.text():
                cursor.setPosition(block.position())
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                fmt = cursor.charFormat()
                role = fmt.property(QTextCharFormat.Property.UserProperty)
                if role in ("warning", "error"):
                    fmt.setForeground(QColor(getattr(ms.current_theme(), role)))
                    cursor.setCharFormat(fmt)
            block = block.next()
