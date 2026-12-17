"""Tray icon and new-device notifications."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from nookwatch.core.storage import Device

MAX_LISTED = 3


def icon_pixmap(size: int, alert: bool = False) -> QPixmap:
    """The house-with-a-dot logo at any pixel size."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 32.0
    house = QPainterPath()
    house.moveTo(16 * s, 3 * s)
    house.lineTo(30 * s, 15 * s)
    house.lineTo(26 * s, 15 * s)
    house.lineTo(26 * s, 29 * s)
    house.lineTo(6 * s, 29 * s)
    house.lineTo(6 * s, 15 * s)
    house.lineTo(2 * s, 15 * s)
    house.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor("#00897b")))
    p.drawPath(house)
    p.setBrush(QBrush(QColor("#ffffff")))
    p.drawEllipse(QPointF(16 * s, 20 * s), 4.5 * s, 4.5 * s)
    if alert:
        p.setPen(QPen(QColor("#ffffff"), max(1.0, 1.5 * s)))
        p.setBrush(QBrush(QColor("#f57c00")))
        p.drawEllipse(QRectF(19 * s, 1 * s, 12 * s, 12 * s))
    p.end()
    return pm


def app_icon(alert: bool = False) -> QIcon:
    """A small house with a dot, drawn in code (packaging/nookwatch.ico is rendered from the same code)."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        icon.addPixmap(icon_pixmap(size, alert))
    return icon


def describe(d: Device) -> str:
    label = d.display_name or d.maker or "Unknown maker"
    return f"{label} ({d.last_ip}, {d.mac})"


def alert_message(devices: list[Device]) -> tuple[str, str]:
    """Title and body for a new-device notification."""
    if len(devices) == 1:
        return "New device on your network", describe(devices[0])
    lines = [describe(d) for d in devices[:MAX_LISTED]]
    if len(devices) > MAX_LISTED:
        lines.append(f"and {len(devices) - MAX_LISTED} more")
    return f"{len(devices)} new devices on your network", "\n".join(lines)


class Tray(QSystemTrayIcon):
    open_requested = Signal()
    scan_requested = Signal()
    settings_requested = Signal()
    quit_requested = Signal()
    alert_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(app_icon(), parent)
        self._icons = {False: self.icon(), True: app_icon(alert=True)}
        self._showing_alert = False
        menu = QMenu()
        self.open_action = QAction("Open Nookwatch", menu)
        self.open_action.triggered.connect(self.open_requested)
        self.scan_action = QAction("Scan now", menu)
        self.scan_action.triggered.connect(self.scan_requested)
        settings_action = QAction("Settings...", menu)
        settings_action.triggered.connect(self.settings_requested)
        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self.quit_requested)
        menu.addAction(self.open_action)
        menu.addAction(self.scan_action)
        menu.addSeparator()
        menu.addAction(settings_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        menu.setDefaultAction(self.open_action)
        self._menu = menu  # keep a reference; the tray doesn't own it
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)
        self.messageClicked.connect(self._on_message_clicked)
        self.setToolTip("Nookwatch")

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_requested.emit()

    def _on_message_clicked(self) -> None:
        if self._showing_alert:
            self.alert_clicked.emit()

    def set_scanning(self, scanning: bool) -> None:
        self.scan_action.setEnabled(not scanning)

    def set_pending(self, count: int) -> None:
        """Badge the icon while there are unacknowledged new devices."""
        self.setIcon(self._icons[count > 0])

    def notify_new(self, devices: list[Device]) -> tuple[str, str] | None:
        if not devices:
            return None
        title, body = alert_message(devices)
        self._showing_alert = True
        self.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 10_000)
        return title, body

    def notify_info(self, title: str, body: str) -> None:
        self._showing_alert = False
        self.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 5_000)
