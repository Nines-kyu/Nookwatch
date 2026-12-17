"""Runs scans off the UI thread and records them; the window and tray both talk to this."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from nookwatch.core import service
from nookwatch.core.network import NetworkInfo
from nookwatch.core.service import ScanCycle
from nookwatch.core.settings import Settings
from nookwatch.core.storage import ApplyOutcome, Store, utcnow

log = logging.getLogger(__name__)


class ScanRunner(QObject):
    """Runs one sweep at a time on a short-lived worker thread.

    The sweep touches no storage; results come back to the UI thread through queued signals.
    """

    _done = Signal(object)  # ScanCycle
    _error = Signal(str, object)  # message, started_at

    def __init__(self, sweep_fn: Callable[..., ScanCycle] = service.sweep, parent=None):
        super().__init__(parent)
        self._sweep_fn = sweep_fn
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, settings: Settings, named_macs: frozenset[str] = frozenset()) -> bool:
        if self.running:
            return False
        self._stop = threading.Event()
        stop = self._stop
        started = utcnow()

        def work() -> None:
            try:
                cycle = self._sweep_fn(settings, stop=stop, named_macs=named_macs)
            except Exception as exc:  # reported to the UI, not raised on a dead thread
                log.exception("Scan failed")
                self._error.emit(str(exc) or type(exc).__name__, started)
                return
            self._done.emit(cycle)

        self._thread = threading.Thread(target=work, name="nookwatch-scan", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)


class Controller(QObject):
    scan_started = Signal()
    scan_finished = Signal(object)  # ApplyOutcome
    scan_failed = Signal(str)
    devices_changed = Signal()

    def __init__(self, store: Store, settings: Settings, runner: ScanRunner | None = None, parent=None):
        super().__init__(parent)
        self.store = store
        self.settings = settings
        self.runner = runner or ScanRunner(parent=self)
        self.runner._done.connect(self._on_done)
        self.runner._error.connect(self._on_error)
        self.last_info: NetworkInfo | None = None
        self.last_error = ""
        self._busy = False  # true from start until the result has been recorded

    @property
    def scanning(self) -> bool:
        return self._busy

    def scan_now(self) -> bool:
        if self._busy or not self.runner.start(self.settings, frozenset(self.store.named_macs())):
            return False
        self._busy = True
        self.scan_started.emit()
        return True

    def shutdown(self) -> None:
        self.runner.stop()

    def _on_done(self, cycle: ScanCycle) -> None:
        try:
            outcome: ApplyOutcome = service.record(self.store, cycle, self.settings)
        except Exception as exc:
            log.exception("Recording the scan failed")
            self._busy = False
            self.last_error = str(exc) or type(exc).__name__
            self.scan_failed.emit(self.last_error)
            return
        self._busy = False
        self.last_info = cycle.info
        self.last_error = ""
        self.devices_changed.emit()
        self.scan_finished.emit(outcome)

    def _on_error(self, message: str, started) -> None:
        self._busy = False
        self.store.record_failed_scan(started, message)
        self.last_error = message
        self.scan_failed.emit(message)
