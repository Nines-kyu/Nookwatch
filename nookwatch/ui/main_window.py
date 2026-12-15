"""Main window: device table with filtering, inline editing and a Scan now button."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core.storage import DEVICE_TYPES, Device
from nookwatch.ui import state, theme
from nookwatch.ui.controller import Controller
from nookwatch.ui.models import (
    COL_FIRST,
    COL_IP,
    COL_KNOWN,
    COL_LAST,
    COL_MAC,
    COL_MAKER,
    COL_NAME,
    COL_OWNER,
    COL_STATUS,
    COL_TYPE,
    COLUMNS,
    DeviceFilterProxy,
    DeviceTableModel,
    local_time,
)
from nookwatch.ui.table_view import DeviceDelegate, FlatHeader

RELATIVE_REFRESH_MS = 30_000  # only ticks while the window is visible

# Default widths in px; Name takes whatever is left.
DEFAULT_WIDTHS = {
    COL_STATUS: 124, COL_IP: 108, COL_MAC: 140, COL_MAKER: 150, COL_OWNER: 84, COL_TYPE: 84,
    COL_KNOWN: 76, COL_FIRST: 100, COL_LAST: 100,
}


class TypeDelegate(DeviceDelegate):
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
        self.resize(1240, 660)
        self.setMinimumSize(880, 420)

        self.model = DeviceTableModel(controller.store, self)
        self.proxy = DeviceFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        # Top bar: summary chips (they are the status filter), search, actions
        self.chips: dict[str, QPushButton] = {}
        chip_group = QButtonGroup(self)
        chip_group.setExclusive(True)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        for name in DeviceFilterProxy.FILTERS:
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, n=name: self.proxy.set_status(n))
            chip_group.addButton(chip)
            self.chips[name] = chip
            bar.addWidget(chip)
        self.chips["All"].setChecked(True)
        bar.addStretch(1)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by name, IP, MAC, maker, owner...")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMinimumWidth(300)
        self.filter_edit.textChanged.connect(self.proxy.set_text)
        bar.addWidget(self.filter_edit)
        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(self.settings_requested)
        bar.addWidget(self.settings_button)
        self.scan_button = QPushButton("Scan now")
        self.scan_button.setObjectName("primary")
        self.scan_button.clicked.connect(controller.scan_now)
        bar.addWidget(self.scan_button)

        # Table
        self.table = QTableView()
        self.header = FlatHeader(self.table)
        self.table.setHorizontalHeader(self.header)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFrameShape(QTableView.Shape.NoFrame)
        self.table.setMouseTracking(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(theme.ROW_HEIGHT)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.table.setItemDelegate(DeviceDelegate(self.table))
        self.table.setItemDelegateForColumn(COL_TYPE, TypeDelegate(self.table))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self._setup_columns()

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 14, 16, 8)
        layout.setSpacing(12)
        layout.addLayout(bar)
        layout.addWidget(self.table)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

        self.scan_label = QLabel()
        self.scan_label.setContentsMargins(10, 0, 0, 4)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().addWidget(self.scan_label, 1)

        # Relative times ("3 min ago") are refreshed only while the window is on screen.
        self.time_timer = QTimer(self)
        self.time_timer.setInterval(RELATIVE_REFRESH_MS)
        self.time_timer.timeout.connect(self.model.refresh_times)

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

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.model.refresh_times()
        self.time_timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.time_timer.stop()
        self.save_ui_state()

    # -------------------------------------------------------------- columns

    def _setup_columns(self) -> None:
        header = self.header
        header.setSectionsMovable(True)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        fm = self.table.fontMetrics()
        self._min_widths = {  # IP and MAC always show in full
            COL_IP: fm.horizontalAdvance("255.255.255.255") + 2 * theme.PAD + 10,
            COL_MAC: fm.horizontalAdvance("00:00:00:00:00:00") + 2 * theme.PAD + 10,
        }
        for col, width in DEFAULT_WIDTHS.items():
            header.resizeSection(col, max(width, self._min_widths.get(col, 0)))
        saved = state.load()
        widths = saved.get("widths")
        if isinstance(widths, dict):
            for key, width in widths.items():
                if key.isdigit() and 0 <= int(key) < len(COLUMNS) and int(key) != COL_NAME \
                        and isinstance(width, int) and 30 <= width <= 800:
                    header.resizeSection(int(key), width)
        for col, minimum in self._min_widths.items():
            if header.sectionSize(col) < minimum:
                header.resizeSection(col, minimum)
        header.sectionResized.connect(self._enforce_min_width)
        order = saved.get("order")
        if isinstance(order, list) and sorted(order) == list(range(len(COLUMNS))):
            for visual, logical in enumerate(order):
                header.moveSection(header.visualIndex(logical), visual)
        sort = saved.get("sort")
        if (isinstance(sort, list) and len(sort) == 2 and sort[0] in range(len(COLUMNS)) and sort[1] in (0, 1)):
            self.table.sortByColumn(sort[0], Qt.SortOrder(sort[1]))
        else:
            self.table.sortByColumn(COL_STATUS, Qt.SortOrder.AscendingOrder)

    def _enforce_min_width(self, col: int, _old: int, new: int) -> None:
        minimum = self._min_widths.get(col)
        if minimum and new < minimum:
            self.header.resizeSection(col, minimum)

    def save_ui_state(self) -> None:
        header = self.header
        state.save({
            "widths": {str(c): header.sectionSize(c) for c in range(len(COLUMNS)) if c != COL_NAME},
            "order": [header.logicalIndex(v) for v in range(len(COLUMNS))],
            "sort": [header.sortIndicatorSection(), header.sortIndicatorOrder().value],
        })

    @property
    def current_filter(self) -> str:
        return self.proxy.status

    def show_new_only(self) -> None:
        self.chips["New"].click()

    # -------------------------------------------------------------- updates

    def reload(self) -> None:
        self.model.reload()
        self._update_counts()

    def _update_counts(self) -> None:
        devices = [self.model.device_at(r) for r in range(self.model.rowCount())]
        counts = {
            "Online": sum(d.online for d in devices),
            "Offline": sum(not d.online for d in devices),
            "All": len(devices),
            "New": sum(d.is_new for d in devices),
            "Unknown": sum(not d.known for d in devices),
        }
        for name, chip in self.chips.items():
            chip.setText(f"{name}  {counts[name]}")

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
