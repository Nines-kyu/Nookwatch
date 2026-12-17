"""Settings dialog."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from nookwatch.core.settings import Settings
from nookwatch.core.win32 import AdapterInfo

log = logging.getLogger(__name__)

AUTO = "Automatic"


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, autostart_enabled: bool,
                 list_adapters: Callable[[], list[AdapterInfo]] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nookwatch settings")

        # Watching
        self.interval = QSpinBox()
        self.interval.setRange(1, 24 * 60)
        self.interval.setSuffix(" min")
        self.interval.setValue(settings.scan_interval_minutes)
        self.offline_after = QSpinBox()
        self.offline_after.setRange(1, 100)
        self.offline_after.setSuffix(" missed scans")
        self.offline_after.setValue(settings.offline_after_missed)
        self.retention = QSpinBox()
        self.retention.setRange(1, 3650)
        self.retention.setSuffix(" days")
        self.retention.setToolTip("Online history older than this is deleted after each scan.")
        self.retention.setValue(settings.history_retention_days)
        self.notify = QCheckBox("Notify when a device that isn't marked known appears")
        self.notify.setChecked(settings.notify_new_devices)
        self.mdns = QCheckBox("Look up device names with mDNS (Bonjour) after each scan")
        self.mdns.setToolTip("Listens on UDP port 5353 for a few seconds during a scan, then closes it again.\n"
                             "Windows Firewall may ask about this once.")
        self.mdns.setChecked(settings.mdns_enabled)
        self.netbios = QCheckBox("Ask devices that still have no name for their NetBIOS name")
        self.netbios.setToolTip("A tiny UDP query (port 137) to devices without a name, only during a scan.")
        self.netbios.setChecked(settings.netbios_enabled)

        watch = QFormLayout()
        watch.addRow("Scan every", self.interval)
        watch.addRow("Mark offline after", self.offline_after)
        watch.addRow("Keep history for", self.retention)
        watch.addRow(self.notify)
        watch.addRow(self.mdns)
        watch.addRow(self.netbios)
        watch_box = QGroupBox("Watching")
        watch_box.setLayout(watch)

        # Network
        self.adapter = QComboBox()
        self.adapter.setEditable(True)
        self.adapter.addItem(AUTO)
        for a in self._adapters(list_adapters):
            self.adapter.addItem(a.name)
        self.adapter.setCurrentText(settings.adapter_override or AUTO)
        self.subnet = QLineEdit(settings.subnet_override)
        self.subnet.setPlaceholderText("Automatic (e.g. 192.168.1.0/24)")
        self.subnet_error = QLabel()
        self.subnet_error.setStyleSheet("color: #ff8a80")
        self.subnet_error.hide()
        self.subnet.textChanged.connect(self._validate)

        net = QFormLayout()
        net.addRow("Adapter", self.adapter)
        subnet_field = QVBoxLayout()  # the error sits under the field and only takes room when there is one
        subnet_field.setSpacing(4)
        subnet_field.addWidget(self.subnet)
        subnet_field.addWidget(self.subnet_error)
        net.addRow("Subnet", subnet_field)
        net_box = QGroupBox("Network")
        net_box.setLayout(net)

        # Window
        self.minimize_to_tray = QCheckBox("Minimise to the tray")
        self.minimize_to_tray.setChecked(settings.minimize_to_tray)
        self.close_to_tray = QCheckBox("Closing the window keeps Nookwatch running in the tray")
        self.close_to_tray.setChecked(settings.close_to_tray)
        self.start_with_windows = QCheckBox("Start with Windows (in the tray)")
        self.start_with_windows.setChecked(autostart_enabled)
        win = QVBoxLayout()
        for w in (self.minimize_to_tray, self.close_to_tray, self.start_with_windows):
            win.addWidget(w)
        win_box = QGroupBox("Window")
        win_box.setLayout(win)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(watch_box)
        layout.addWidget(net_box)
        layout.addWidget(win_box)
        layout.addWidget(self.buttons)
        self._validate()

    @staticmethod
    def _adapters(list_adapters) -> list[AdapterInfo]:
        if list_adapters is None:
            from nookwatch.core.win32 import list_adapters
        try:
            return [a for a in list_adapters() if a.is_up]
        except (OSError, AssertionError) as exc:
            log.warning("Could not list adapters: %s", exc)
            return []

    def _validate(self) -> bool:
        text = self.subnet.text().strip()
        error = ""
        if text:
            try:
                ipaddress.IPv4Network(text, strict=False)
            except ValueError:
                error = "Not a valid IPv4 subnet (use CIDR, e.g. 192.168.1.0/24)"
        self.subnet_error.setText(error)
        self.subnet_error.setVisible(bool(error))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not error)
        return not error

    def apply_to(self, settings: Settings) -> None:
        settings.scan_interval_minutes = self.interval.value()
        settings.offline_after_missed = self.offline_after.value()
        settings.history_retention_days = self.retention.value()
        settings.notify_new_devices = self.notify.isChecked()
        settings.mdns_enabled = self.mdns.isChecked()
        settings.netbios_enabled = self.netbios.isChecked()
        adapter = self.adapter.currentText().strip()
        settings.adapter_override = "" if adapter in ("", AUTO) else adapter
        subnet = self.subnet.text().strip()
        settings.subnet_override = str(ipaddress.IPv4Network(subnet, strict=False)) if subnet else ""
        settings.minimize_to_tray = self.minimize_to_tray.isChecked()
        settings.close_to_tray = self.close_to_tray.isChecked()
        settings.start_with_windows = self.start_with_windows.isChecked()
        settings.normalised()
