import sys
from functools import partial
import logging
import os
from pathlib import Path

import medusa_style as ms
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget
from PySide6.QtCore import QSettings, QTimer, Slot

from medusa_analyzer.frontend.dashboard import DashboardPage, build_dashboard_catalog
from medusa_analyzer.frontend.experiments import create_experiment_page, discover_experiments, preload_experiment
from medusa_analyzer.frontend.worker import TaskRunner, Worker
from medusa_analyzer.frontend.widgets.loading_overlay import LoadingOverlay
from medusa_analyzer.frontend.router import Router
from medusa_analyzer.frontend.scroll_wheel import ScrollWheelFilter
from medusa_analyzer.frontend.splash import SplashScreen
from medusa_analyzer.frontend.window_theme import apply_windows_title_bar_theme

logger = logging.getLogger(__name__) # logger para que cuando haya un error sea vea de dónde viene

# Punto de entrada visual de tu aplicación: crea la ventana principal, carga los experimentos disponibles,
# monta el dashboard, registra rutas y arranca Qt. NOTA IMPORTANTE: el addWidget al stackWidget se hace dentro
# del router
def _log_file_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "MedusaAnalyzer" / "MedusaAnalyzer.log"


def _configure_logging() -> Path:
    log_path = _log_file_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )

    def _handle_exception(exc_type, exc_value, exc_traceback):
        logging.getLogger(__name__).exception(
            "Unhandled exception",
            exc_info=(exc_type, exc_value, exc_traceback),
        )

    sys.excepthook = _handle_exception
    return log_path


def _configure_windows_app_id() -> None:
    if sys.platform != "win32":
        return

    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "MedusaBCI.MedusaAnalyzer"
        )
    except Exception:
        logger.debug("Could not set Windows application ID", exc_info=True)


def _application_icon() -> QIcon:
    return QIcon(str(_style_asset_path("medusa_task_icon.png")))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Medusa Analyzer")
        self.setWindowIcon(_application_icon())
        self.resize(1200, 800)
        self.setMinimumSize(1020, 700)

        stack = QStackedWidget() # Creamos el stackWidget, que es el contenedor principal de páginas
        self.setCentralWidget(stack)
        # Creamos un router y le pasamos el stack. El router usará ese stack para registrar páginas y cambiar entre ellas
        self.router = Router(stack)

        self.experiments = discover_experiments()
        self.pages = {}
        categories, items = build_dashboard_catalog(self.experiments)
        # Creamos el dashboard con las categorías y los items detectados
        self.dashboard = DashboardPage(categories, items)
        self.dashboard.route_requested.connect(self._open_experiment)
        self.dashboard.hero.theme_requested.connect(self._change_theme)

        # Registramos la página dashboard en el router con la ruta "dashboard". Después se podrá hacer
        #'self.router.navigate("dashboard")'
        self.router.register("dashboard", self.dashboard)

        for definition in self.experiments:
            self.router.register_factory(definition.route, partial(self._create_page, definition))
        self.router.navigate("dashboard")
        self.loading_overlay = LoadingOverlay(stack)
        self._runner = TaskRunner()
        self._opening = None
        self._loading_delay = QTimer(self)
        self._loading_delay.setSingleShot(True)
        self._loading_delay.timeout.connect(self._show_loading)

    @Slot(str)
    def _change_theme(self, theme: str) -> None:
        if theme != ms.current_theme().name:
            ms.use_theme(theme)
            apply_windows_title_bar_theme(self)
            QSettings().setValue("appearance/theme", theme)

    @Slot(str)
    def _open_experiment(self, route):
        if self._opening is not None:
            return
        definition = next((item for item in self.experiments if item.route == route), None)
        if route in self.router.routes or definition is None:
            self.router.navigate(route)
            return
        self._opening = definition
        self.dashboard.setEnabled(False)
        self._loading_delay.start(90)
        worker = Worker(preload_experiment, definition)
        worker.signals.result.connect(self._experiment_ready)
        worker.signals.error.connect(self._experiment_failed)
        self._runner.start(worker)

    def _show_loading(self):
        if self._opening is not None:
            title = self._opening.info.get("title", self._opening.id.upper())
            self.loading_overlay.start(f"Opening {title}…")

    def _finish_loading(self):
        self._loading_delay.stop()
        self.loading_overlay.hide()
        self.dashboard.setEnabled(True)
        self._opening = None

    @Slot(object)
    def _experiment_ready(self, route):
        self._loading_delay.stop()
        try:
            self.router.navigate(route)
        finally:
            self._finish_loading()

    @Slot(str)
    def _experiment_failed(self, error):
        self._finish_loading()
        logger.error("Experiment loading failed: %s", error)
        QMessageBox.critical(self, "Cannot open experiment", error.splitlines()[0])

    def _create_page(self, definition):
        page = create_experiment_page(definition)
        page.dashboard_requested.connect(lambda: self.router.navigate("dashboard"))
        self.pages[definition.route] = page
        return page

    def showEvent(self, event):
        super().showEvent(event)
        apply_windows_title_bar_theme(self)


def _configure_theme(app: QApplication) -> None:
    # Kernel selects light at first import. Do this on the GUI thread before
    # styling the app, never in the worker that preloads Explorer.
    import medusa.widgets  # noqa: F401

    theme = QSettings().value("appearance/theme", "dark")
    ms.use_theme(theme if theme in ("light", "dark") else "dark")
    ms.qt.load_fonts()
    ms.qt.style_app(app, extra_qss=_analyzer_qss())


def _analyzer_qss() -> str:
    return _style_asset_path("main.qss").read_text(encoding="utf-8")


def _load_stylesheet() -> str:
    return ms.qt.stylesheet(extra_qss=_analyzer_qss())


def _style_asset_path(filename: str) -> Path:
    return Path(__file__).resolve().parent / "styles" / filename


def run() -> int:
    log_path = _configure_logging()
    logger.info("Starting Medusa Analyzer. frozen=%s executable=%s cwd=%s log=%s",
        bool(getattr(sys, "frozen", False)), sys.executable, Path.cwd(), log_path)
    _configure_windows_app_id()
    app = QApplication.instance() or QApplication(sys.argv)
    wheel_filter = ScrollWheelFilter(app)
    app.installEventFilter(wheel_filter)
    app.setApplicationName("Medusa Analyzer") # Ponemos el nombre de la aplicación
    app.setOrganizationName("Medusa BCI")
    # Icono de toda la aplicación
    icon = _application_icon()
    app.setWindowIcon(icon)
    splash = SplashScreen()
    splash.set_state(20, "Loading MEDUSA Analyzer...")
    _configure_theme(app)

    splash.set_state(45, "Loading experiments...")
    window = MainWindow()
    splash.set_state(90, "Opening dashboard...")
    window.show()
    splash.hide(window)

    return app.exec()
