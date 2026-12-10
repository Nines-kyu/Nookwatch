"""Main window: device table with filtering, inline editing and a Scan now button."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core.storage import DEVICE_TYPES, Device
from nookwatch.ui.controller import Controller
from nookwatch.ui.models import COL_STATUS, COL_TYPE, DEVICE_ROLE, DeviceFilterProxy, DeviceTableModel, local_time


class TypeDelegate(QStyledItemDelegate):
    """Editable combo box for the Type column (pick a common type or type your own)."""

    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        combo.setEditable(True)
        combo.addItems(DEVICE_TYPES)
        return combo

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data(Qt.ItemDataRole.EditRole) or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


class MainWindow(QMainWindow):
    settings_requested = Signal()
    devices_edited = Signal()

    def __init__(self, controller: Controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.tray_available = False  # set by the app when a tray icon is showing
        self.quitting = False
        self.setWindowTitle("Nookwatch")
        self.resize(1100, 600)

        self.model = DeviceTableModel(controller.store, self)
        self.proxy = DeviceFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        # Top bar
        self.scan_button = QPushButton("Scan now")
        self.scan_button.clicked.connect(controller.scan_now)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by name, IP, MAC, maker, owner...")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self.proxy.set_text)
        self.status_combo = QComboBox()
        self.status_combo.addItems(DeviceFilterProxy.FILTERS)
        self.status_combo.currentTextChanged.connect(self.proxy.set_status)
        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(self.settings_requested)

        bar = QHBoxLayout()
        bar.addWidget(self.scan_button)
        bar.addWidget(self.filter_edit, 1)
        bar.addWidget(QLabel("Show:"))
        bar.addWidget(self.status_combo)
        bar.addWidget(self.settings_button)

        # Table
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(COL_STATUS, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.table.setItemDelegateForColumn(COL_TYPE, TypeDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)

        layout = QVBoxLayout()
        layout.addLayout(bar)
        layout.addWidget(self.table)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

        self.scan_label = QLabel()
        self.counts_label = QLabel()
        self.statusBar().addWidget(self.scan_label, 1)
        self.statusBar().addPermanentWidget(self.counts_label)

        refresh = QAction(self)
        refresh.setShortcut(QKeySequence(QKeySequence.StandardKey.Refresh))
        refresh.triggered.connect(controller.scan_now)
        self.addAction(refresh)

        controller.scan_started.connect(self._on_scan_started)
        controller.scan_finished.connect(lambda _outcome: self._on_scan_ended())
        controller.scan_failed.connect(lambda _msg: self._on_scan_ended())
        controller.devices_changed.connect(self.reload)
        self.model.edited.connect(lambda _mac: self._update_counts())
        self.model.edited.connect(lambda _mac: self.devices_edited.emit())

        self.reload()
        self._on_scan_ended()
        if controller.scanning:
            self._on_scan_started()

    # -------------------------------------------------------------- tray behaviour

    def closeEvent(self, event) -> None:
        if not self.quitting and self.tray_available and self.controller.settings.close_to_tray:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self.tray_available
            and self.controller.settings.minimize_to_tray
        ):
            QTimer.singleShot(0, self.hide)

    def show_new_only(self) -> None:
        self.status_combo.setCurrentText("New")

    # -------------------------------------------------------------- updates

    def reload(self) -> None:
        self.model.reload()
        self.table.resizeColumnsToContents()
        for col in range(self.model.columnCount()):
            self.table.setColumnWidth(col, min(self.table.columnWidth(col) + 12, 320))
        self._update_counts()

    def _update_counts(self) -> None:
        devices = [self.model.device_at(r) for r in range(self.model.rowCount())]
        online = sum(d.online for d in devices)
        new = sum(d.is_new for d in devices)
        text = f"{online} online / {len(devices)} devices"
        if new:
            text += f" / {new} new"
        self.counts_label.setText(text)

    def _on_scan_started(self) -> None:
        self.scan_button.setEnabled(False)
        self.scan_button.setText("Scanning...")
        self.scan_label.setText("Scanning the network...")

    def _on_scan_ended(self) -> None:
        self.scan_button.setEnabled(True)
        self.scan_button.setText("Scan now")
        self.scan_label.setText(self.last_scan_text())

    def last_scan_text(self) -> str:
        run = self.controller.store.last_scan()
        if run is None:
            return "No scans yet"
        when = local_time(run.finished_at)
        if run.error and run.error != "cancelled":
            return f"Last scan {when} failed: {run.error}"
        info = self.controller.last_info
        where = f" on {run.network}" if run.network else ""
        via = f" via {info.adapter_name}" if info and info.adapter_name else ""
        return f"Last scan {when}{where}{via}: {run.devices_found} devices answered"

    # -------------------------------------------------------------- context menu

    def selected_devices(self) -> list[Device]:
        rows = {self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        return [self.model.device_at(r) for r in sorted(rows)]

    def _context_menu(self, pos) -> None:
        devices = self.selected_devices()
        if not devices:
            return
        menu = QMenu(self)
        if any(d.is_new for d in devices):
            menu.addAction("Acknowledge", lambda: self._acknowledge(devices))
        if any(not d.known for d in devices):
            menu.addAction("Mark as known", lambda: self._set_known(devices, True))
        if any(d.known for d in devices):
            menu.addAction("Mark as not known", lambda: self._set_known(devices, False))
        menu.addSeparator()
        if len(devices) == 1:
            d = devices[0]
            menu.addAction("Copy IP", lambda: QGuiApplication.clipboard().setText(d.last_ip))
            menu.addAction("Copy MAC", lambda: QGuiApplication.clipboard().setText(d.mac))
            menu.addAction("Edit notes...", lambda: self._edit_notes(d))
            menu.addSeparator()
        menu.addAction("Forget device" + ("s" if len(devices) > 1 else "") + "...", lambda: self._forget(devices))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _acknowledge(self, devices: list[Device]) -> None:
        self.controller.store.acknowledge(d.mac for d in devices)
        self.model.refresh_macs(d.mac for d in devices)
        self._update_counts()
        self.devices_edited.emit()

    def _set_known(self, devices: list[Device], known: bool) -> None:
        for d in devices:
            self.controller.store.update_device(d.mac, known=known)
        self.model.refresh_macs(d.mac for d in devices)
        self._update_counts()
        self.devices_edited.emit()

    def _edit_notes(self, device: Device) -> None:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getMultiLineText(self, "Notes", f"Notes for {device.name or device.mac}:", device.notes)
        if ok:
            self.controller.store.update_device(device.mac, notes=text.strip())
            self.model.refresh_macs([device.mac])

    def _forget(self, devices: list[Device]) -> None:
        names = ", ".join(d.name or d.mac for d in devices[:5]) + ("..." if len(devices) > 5 else "")
        answer = QMessageBox.question(
            self, "Forget devices",
            f"Remove {names} from the list? They will show up as new if they are seen again.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            for d in devices:
                self.controller.store.delete_device(d.mac)
            self.reload()
            self.devices_edited.emit()
