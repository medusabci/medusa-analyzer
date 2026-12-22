"""Map Analyzer workflow states to MEDUSA Style notices."""

from PySide6.QtWidgets import QLabel


class SelectionStatus(QLabel):
    def __init__(self, text: str = "", status: str = "idle"):
        super().__init__(text)
        self.setObjectName("selectionStatus")
        self.setProperty("role", "notice")
        self.setWordWrap(True)
        self.set_status(status)
        if not text:
            self.hide()

    def clear(self) -> None:
        super().clear()
        self.hide()

    def set_status(self, status: str, text: str | None = None) -> None:
        if text is not None:
            self.setText(text)
            self.setHidden(not text)
        if self.property("status") != status:
            self.setProperty("status", status)
            self.setProperty("state", {"idle": "info", "ready": "success"}.get(status, status))
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
