import traceback
from collections.abc import Callable
from typing import Any
from PySide6.QtCore import QObject, QRunnable, Signal, Slot, QThreadPool


class WorkerSignals(QObject):
    """Señales que tendrá el worker. Son como canales de comunicación desde el hilo de fondo
    hacia la interfaz."""
    # Definimos una señal de progreso TIPO 'worker.signals.progress.emit(35)' que significa 'voy por 35%'.
    # Luego se conecta esa señal con la barra de progreso.
    progress = Signal(int)
    logging = Signal(str,str)
    # Definimos una señal que manda el resultado final si toodo fue bien.
    result = Signal(object)
    error = Signal(str) # señal que manda texto de error si algo falla
    finished = Signal()


class Worker(QRunnable):
    def __init__(self, function: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals() # guardamos las señales del worker

    @Slot()
    def run(self) -> None:
        try:
            last_progress = None

            def report_progress(value):
                nonlocal last_progress
                percent = int(value)
                if percent != last_progress:
                    self.signals.progress.emit(percent)
                    last_progress = percent

            self.kwargs["progress_callback"] = report_progress
            self.kwargs["log_callback"] = self.signals.logging.emit # vamos emitiendo logs
            result_from_function = self.function(*self.args, **self.kwargs)
            self.signals.result.emit(result_from_function) # emitimos resultado de la función lanzada en 2º plano
        except Exception as exc:
            self.signals.error.emit(f"{str(exc).strip() or type(exc).__name__}\n{traceback.format_exc()}")
        finally:
            self.signals.finished.emit() # emitimos señal de completado

class TaskRunner:
    def __init__(self):
        self.pool = QThreadPool.globalInstance()
        self._active: set[Worker] = set()

    def start(self, worker: Worker) -> None:
        self._active.add(worker)
        worker.signals.finished.connect(lambda: self._active.discard(worker))
        # Ejecutamos el worker en un hilo de fondo. Esto llama automáticamente a worker.run()
        try:
            self.pool.start(worker)
        except Exception as exc:
            # A rejected task never reaches Worker.run() or its finally block.
            worker.signals.error.emit(str(exc).strip() or type(exc).__name__)
            worker.signals.finished.emit()
