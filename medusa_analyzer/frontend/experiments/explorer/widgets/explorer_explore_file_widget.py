from typing import Optional
from medusa_analyzer.frontend.worker import TaskRunner, Worker

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QPushButton, QHBoxLayout,
                               QFileDialog, QMessageBox, QSpacerItem, QSizePolicy)

from medusa.core.data.recording import Recording
from medusa.widgets import RecordingInspectorWindow


def _read_recording(path, progress_callback, log_callback):
    return Recording.load(path)


class ExplorerExploreFileWidget(QWidget):
    def __init__(self, experiment_info: dict, defaults: dict, state: dict):
        super().__init__()

        self.allowed_extensions = defaults['load_data']['allowed_extensions']

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(10, 10, 10, 10)

        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(0, 0, 0, 0)
        button = QPushButton("Load Recording...")
        self.runner = TaskRunner()
        self.load_button = button
        button.setProperty("variant", "secondary")
        button.clicked.connect(self._on_load_button_clicked)
        button_layout.addWidget(button)
        self.main_layout.addLayout(button_layout)

        # Crear espaciador vertical expansivo
        vertical_spacer = QSpacerItem(20, 40, QSizePolicy.Minimum, QSizePolicy.Expanding)
        self.main_layout.addSpacerItem(vertical_spacer)

        self.inspector_window: Optional[RecordingInspectorWindow] = None

    def _on_load_button_clicked(self) -> None:
        """Abre un diálogo para seleccionar el archivo y lo carga."""
        # Formateamos la lista para asegurar que cada extensión tenga el prefijo "*."
        # Esto funciona tanto si la lista tiene ['.medusa', '.bdf'] como ['medusa', 'bdf']
        extensions_str = " ".join([f"*{ext}" if ext.startswith(".") else f"*.{ext}" for ext in self.allowed_extensions])

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            caption="Select MEDUSA File",
            dir="",
            filter=f"Data Files ({extensions_str});;All Files (*)"
        )

        # Si el usuario cierra la ventana sin seleccionar nada, salimos
        if not file_path:
            return

        self.load_button.setEnabled(False)
        self.load_button.setText("Loading recording...")
        worker = Worker(_read_recording, file_path)
        worker.signals.result.connect(self._display_recording)
        worker.signals.error.connect(self._load_error)
        worker.signals.finished.connect(self._load_finished)
        self.runner.start(worker)

    @Slot()
    def _load_finished(self):
        self.load_button.setText("Load Recording...")
        self.load_button.setEnabled(True)

    @Slot(str)
    def _load_error(self, message):
        detail = message.partition("\n")[0].strip() or "Invalid MEDUSA recording."
        QMessageBox.critical(self, "Load Error", f"Could not load file:\n{detail}")

    @Slot(object)
    def _display_recording(self, recording):
        try:
            self.load_recording(recording)
        except Exception as exc:
            self._load_error(str(exc) or type(exc).__name__)

    def load_recording(self, recording: Recording) -> None:
        """Inicializa y emebe el inspector utilizando el objeto Recording."""
        if not isinstance(recording, Recording) or not recording.data:
            raise ValueError("The selected file contains no recording data.")
        inspector = RecordingInspectorWindow(recording)
        if self.inspector_window is not None:
            self.main_layout.removeWidget(self.inspector_window)
            self.inspector_window.deleteLater()

        self.inspector_window = inspector
        self.inspector_window.setWindowFlags(Qt.Widget)
        self.inspector_window.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # Insertar el widget en el layout
        self.main_layout.insertWidget(1, self.inspector_window)

        # Asignar un factor de estiramiento alto (1) al índice donde se insertó el inspector
        # Esto forzará al widget a expandirse y aplastará al espaciador vertical
        self.main_layout.setStretch(1, 1)

        if hasattr(self.inspector_window, 'widget'):
            # Ocultar los botones inferiores sin eliminarlos de memoria
            self.inspector_window.widget._apply_btn.hide()
            self.inspector_window.widget._revert_btn.hide()

            # Conexión de señales
            self.inspector_window.widget.dirty.connect(self._on_dirty_state_changed)
            self.inspector_window.widget.validated.connect(self._on_validation_completed)
            self.inspector_window.widget.applied.connect(self._on_changes_applied)

    # --- Callbacks de señales ---

    def _on_dirty_state_changed(self, is_dirty: bool) -> None:
        pass

    def _on_validation_completed(self, issues: list) -> None:
        pass

    def _on_changes_applied(self, recording: Recording) -> None:
        pass
