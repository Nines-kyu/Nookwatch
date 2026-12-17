"""Desktop app: tray icon, scheduled scans, notifications, main window on demand."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QSystemTrayIcon

from nookwatch.core import appid, autostart
from nookwatch.core import settings as settings_mod
from nookwatch.core.settings import Settings
from nookwatch.core.storage import ApplyOutcome, Store
from nookwatch.ui.controller import Controller, ScanRunner
from nookwatch.ui import theme
from nookwatch.ui.main_window import MainWindow
from nookwatch.ui.settings_dialog import SettingsDialog
from nookwatch.ui.tray import Tray, app_icon

log = logging.getLogger(__name__)

FIRST_SCAN_DELAY_MS = 3_000


def instance_name() -> str:
    return f"Nookwatch-{os.environ.get('USERNAME', 'user')}"


class NookwatchApp(QObject):
    """Owns the store, controller, tray and scan timer. The window is created only when first opened."""

    def __init__(
        self,
        store: Store,
        settings: Settings,
        runner: ScanRunner | None = None,
        tray_supported: bool | None = None,
        save_settings: Callable[[Settings], None] = settings_mod.save,
        run_key: autostart.RunKey | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.store = store
        self.settings = settings
        self.save_settings = save_settings
        self.run_key = run_key
        self.controller = Controller(store, settings, runner=runner, parent=self)
        self.window: MainWindow | None = None
        self.last_alert: tuple[str, str] | None = None

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)  # re-armed after each scan: no polling in between
        self.timer.timeout.connect(self.controller.scan_now)

        if tray_supported is None:
            tray_supported = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray: Tray | None = None
        if tray_supported:
            self.tray = Tray(self)
            self.tray.open_requested.connect(self.show_window)
            self.tray.scan_requested.connect(self.controller.scan_now)
            self.tray.settings_requested.connect(self.open_settings)
            self.tray.quit_requested.connect(self.quit)
            self.tray.alert_clicked.connect(self.show_new_devices)
            self.tray.show()

        self.controller.scan_started.connect(self._on_scan_started)
        self.controller.scan_finished.connect(self._on_scan_finished)
        self.controller.scan_failed.connect(self._on_scan_failed)
        self._refresh_tray()

    # -------------------------------------------------------------- scheduling

    def start(self, first_scan_delay_ms: int = FIRST_SCAN_DELAY_MS) -> None:
        self.timer.start(first_scan_delay_ms)

    def schedule_next(self) -> None:
        self.timer.start(self.settings.scan_interval_minutes * 60_000)

    def _on_scan_started(self) -> None:
        self.timer.stop()
        if self.tray:
            self.tray.set_scanning(True)
            self.tray.setToolTip("Nookwatch - scanning...")

    def _on_scan_finished(self, outcome: ApplyOutcome) -> None:
        alerts = self.store.claim_alerts()  # claimed even when muted, so unmuting doesn't replay old ones
        if alerts and self.settings.notify_new_devices and self.tray:
            self.last_alert = self.tray.notify_new(alerts)
        self._after_scan()

    def _on_scan_failed(self, message: str) -> None:
        self._after_scan(error=message)

    def _after_scan(self, error: str = "") -> None:
        self.schedule_next()
        if self.tray:
            self.tray.set_scanning(False)
        self._refresh_tray(error)

    def _refresh_tray(self, error: str = "") -> None:
        if not self.tray:
            return
        pending = self.store.pending_count()
        self.tray.set_pending(pending)
        online = sum(d.online for d in self.store.devices())
        tip = f"Nookwatch - {online} devices online"
        if pending:
            tip += f", {pending} new"
        if error:
            tip = f"Nookwatch - last scan failed: {error}"
        self.tray.setToolTip(tip[:120])

    # -------------------------------------------------------------- window

    def ensure_window(self) -> MainWindow:
        if self.window is None:
            self.window = MainWindow(self.controller)
            self.window.setWindowIcon(app_icon())
            self.window.tray_available = self.tray is not None
            self.window.settings_requested.connect(self.open_settings)
            self.window.devices_edited.connect(self._refresh_tray)
        return self.window

    def show_window(self) -> None:
        w = self.ensure_window()
        if w.isMinimized():
            w.showNormal()
        w.show()
        w.raise_()
        w.activateWindow()

    def show_new_devices(self) -> None:
        self.show_window()
        self.window.show_new_only()

    # -------------------------------------------------------------- settings

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, autostart.is_enabled(self.run_key), parent=self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.apply_settings_dialog(dialog)

    def apply_settings_dialog(self, dialog: SettingsDialog) -> None:
        before = (self.settings.adapter_override, self.settings.subnet_override, self.settings.scan_interval_minutes)
        dialog.apply_to(self.settings)
        self.save_settings(self.settings)
        try:
            if self.settings.start_with_windows != autostart.is_current(self.run_key):
                autostart.set_enabled(self.settings.start_with_windows, self.run_key)
        except OSError as exc:
            QMessageBox.warning(self.window, "Nookwatch", f"Couldn't change the start-with-Windows setting:\n{exc}")
        after = (self.settings.adapter_override, self.settings.subnet_override, self.settings.scan_interval_minutes)
        if after != before and not self.controller.scanning:
            self.schedule_next()

    # -------------------------------------------------------------- lifecycle

    def quit(self) -> None:
        self.timer.stop()
        self.controller.shutdown()
        if self.window is not None:
            self.window.quitting = True
            self.window.close()
        if self.tray:
            self.tray.hide()
        QApplication.quit()


def _signal_running_instance() -> bool:
    """If Nookwatch is already running for this user, ask it to show its window."""
    socket = QLocalSocket()
    socket.connectToServer(instance_name())
    if not socket.waitForConnected(300):
        return False
    socket.write(b"show\n")
    socket.waitForBytesWritten(300)
    socket.disconnectFromServer()
    return True


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    parser = argparse.ArgumentParser(prog="nookwatch-gui")
    parser.add_argument("--minimized", action="store_true", help="start in the tray without opening the window")
    args, qt_args = parser.parse_known_args(argv[1:])

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    appid.set_current_process_id()
    if autostart.is_frozen():
        appid.register_display_name(str(Path(autostart.current_exe()).with_name("nookwatch.ico")))
    qapp = QApplication([argv[0], *qt_args])
    qapp.setApplicationName("Nookwatch")
    theme.apply(qapp)
    qapp.setWindowIcon(app_icon())
    qapp.setQuitOnLastWindowClosed(False)

    if _signal_running_instance():
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(instance_name())
    server.listen(instance_name())

    store = Store()
    settings = settings_mod.load()
    try:
        autostart.refresh()
    except OSError as exc:
        log.warning("could not refresh the start-with-Windows entry: %s", exc)
    app = NookwatchApp(store, settings)

    def on_connection() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.readyRead.connect(lambda c=conn: (c.readAll(), app.show_window()))
            conn.disconnected.connect(conn.deleteLater)

    server.newConnection.connect(on_connection)

    if app.tray is None:
        qapp.setQuitOnLastWindowClosed(True)
    if not args.minimized or app.tray is None:
        app.show_window()
    app.start()
    try:
        return qapp.exec()
    finally:
        app.controller.shutdown()
        server.close()
        store.close()


if __name__ == "__main__":
    sys.exit(main())
