"""Main window: device table with filtering, inline editing and a Scan now button."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QFontMetrics, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyle,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core import history, merge
from nookwatch.core.storage import Device
from nookwatch.ui import state, theme, type_icons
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

NAME_MIN_WIDTH = 160
RELATIVE_REFRESH_MS = 30_000  # only ticks while the window is visible

# Default widths in px; Name takes whatever is left.
DEFAULT_WIDTHS = {
    COL_STATUS: 124, COL_IP: 108, COL_MAC: 140, COL_MAKER: 150, COL_OWNER: 84, COL_TYPE: 144,
    COL_KNOWN: 76, COL_FIRST: 100, COL_LAST: 100,
}


class TypeDelegate(DeviceDelegate):
    """Editable combo box for the Type column (pick a common type or type your own)."""

    def createEditor(self, parent, option, index):
        return type_icons.make_type_combo(parent)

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
        self.duplicates_button = QPushButton()
        self.duplicates_button.setToolTip("Devices that share a name are probably one device with several private MACs")
        self.duplicates_button.clicked.connect(lambda: self.merge_same_name())
        self.duplicates_button.hide()
        bar.addWidget(self.duplicates_button)
        self.import_button = QPushButton("Import names...")
        self.import_button.setToolTip("Name devices from a list copied out of your router")
        self.import_button.clicked.connect(self.import_names)
        bar.addWidget(self.import_button)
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
        self.table.setIconSize(QSize(16, 16))
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(theme.ROW_HEIGHT)
        # Double-click opens the details; F2 or "Rename" in the context menu edits the cell in place.
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.doubleClicked.connect(self._open_details_at)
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

    def remeasure_columns(self) -> None:
        self._measure_min_widths()
        self._clamp_to_minimums()
        self.fill_name()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.DevicePixelRatioChange):
            if hasattr(self, "_min_widths"):
                self.remeasure_columns()
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self.tray_available
            and self.controller.settings.minimize_to_tray
        ):
            QTimer.singleShot(0, self.hide)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.remeasure_columns()
        handle = self.windowHandle()
        if handle is not None and not getattr(self, "_screen_hooked", False):
            self._screen_hooked = True
            handle.screenChanged.connect(lambda _screen: self.remeasure_columns())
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
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)  # File Explorer style: only the dragged column changes
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._min_widths: dict[int, int] = {COL_NAME: NAME_MIN_WIDTH}
        self._filling = False
        self._viewport_width = -1
        self._measure_min_widths()
        for col, width in DEFAULT_WIDTHS.items():
            header.resizeSection(col, width)
        saved = state.load()
        widths = saved.get("widths")
        if isinstance(widths, dict):
            for key, width in widths.items():
                if key.isdigit() and 0 <= int(key) < len(COLUMNS) and int(key) != COL_NAME \
                        and isinstance(width, int) and 30 <= width <= 1000:
                    header.resizeSection(int(key), width)
        self._clamp_to_minimums()
        header.sectionResized.connect(self._enforce_min_width)
        header.released.connect(lambda: self.fill_name(grow_only=True))
        self.table.setProperty("hoverRow", -1)
        self.table.viewport().installEventFilter(self)
        order = saved.get("order")
        if isinstance(order, list) and sorted(order) == list(range(len(COLUMNS))):
            for visual, logical in enumerate(order):
                header.moveSection(header.visualIndex(logical), visual)
        sort = saved.get("sort")
        if (isinstance(sort, list) and len(sort) == 2 and sort[0] in range(len(COLUMNS)) and sort[1] in (0, 1)):
            self.table.sortByColumn(sort[0], Qt.SortOrder(sort[1]))
        else:
            self.table.sortByColumn(COL_STATUS, Qt.SortOrder.AscendingOrder)

    def _measure_min_widths(self) -> None:
        """IP and MAC must always show in full: measure with the font and margins actually in use now.

        Measured after the table is polished (the stylesheet sets the font size) and again whenever
        the font, style or screen scaling changes.
        """
        self.table.ensurePolished()
        style = self.table.style()
        text_margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, self.table) + 1
        extra = 2 * theme.PAD + 2 * text_margin + 8
        fm = QFontMetrics(self.table.font())
        for col, sample in ((COL_IP, "255.255.255.255"), (COL_MAC, "00:00:00:00:00:00")):
            self._min_widths[col] = max(fm.horizontalAdvance(sample) + extra, self.table.sizeHintForColumn(col))

    def _clamp_to_minimums(self) -> None:
        for col, minimum in self._min_widths.items():
            if col != COL_NAME and self.header.sectionSize(col) < minimum:
                self.header.resizeSection(col, minimum)
        if self.header.sectionSize(COL_NAME) < NAME_MIN_WIDTH:
            self.header.resizeSection(COL_NAME, NAME_MIN_WIDTH)

    def _enforce_min_width(self, col: int, _old: int, new: int) -> None:
        minimum = self._min_widths.get(col)
        if minimum and new < minimum and not self._filling:
            self.header.resizeSection(col, minimum)

    def fill_name(self, grow_only: bool = False) -> None:
        """Give spare width to Name (never to the column being dragged).

        After a drag it only grows (so widening a column pushes the ones to its right and, if needed,
        shows a scrollbar, like File Explorer); on window resize it also shrinks back to fit.
        """
        if self._filling:
            return
        header = self.header
        spare = self.table.viewport().width() - header.length()
        name = header.sectionSize(COL_NAME)
        target = name + spare
        if grow_only and spare <= 0:
            return
        target = max(target, NAME_MIN_WIDTH)
        if target != name:
            self._filling = True
            try:
                header.resizeSection(COL_NAME, target)
            finally:
                self._filling = False

    def _set_hover_row(self, row: int) -> None:
        if self.table.property("hoverRow") != row:
            self.table.setProperty("hoverRow", row)
            self.table.viewport().update()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.table.viewport():
            if event.type() == QEvent.Type.MouseMove:
                self._set_hover_row(self.table.rowAt(int(event.position().y())))
            elif event.type() in (QEvent.Type.Leave, QEvent.Type.Wheel):
                self._set_hover_row(-1)
        if obj is self.table.viewport() and event.type() == QEvent.Type.Resize:
            width = self.table.viewport().width()
            if width != self._viewport_width:  # not when only the horizontal scrollbar appeared (height change)
                self._viewport_width = width
                self.fill_name()
        return super().eventFilter(obj, event)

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

    def _update_duplicates_button(self) -> None:
        groups = merge.name_groups(self.model.devices())
        extra = sum(len(g) - 1 for g in groups)
        self.duplicates_button.setVisible(bool(groups))
        self.duplicates_button.setText(f"Merge duplicates ({extra})")

    def merge_same_name(self, device: Device | None = None) -> int:
        """Merge devices that share a name into one, after one confirmation in the dialog. Never automatic."""
        from nookwatch.ui.merge_group_dialog import MergeGroupDialog

        groups = merge.name_groups(self.model.devices())
        if not groups:
            return 0
        dialog = MergeGroupDialog(groups, [device] if device else None, self)
        merged = 0
        if dialog.exec() == dialog.DialogCode.Accepted:
            merged = self.controller.store.merge_many(dialog.target_mac, dialog.source_macs)
            self.reload()
            self.scan_label.setText(f"Merged {merged} device{'s' if merged != 1 else ''} into one")
            self.devices_edited.emit()
        dialog.deleteLater()
        return merged

    def _update_counts(self) -> None:
        self._update_duplicates_button()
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

    def import_names(self) -> int:
        """Open the router-list import dialog; returns how many names were applied."""
        from nookwatch.ui.import_dialog import ImportNamesDialog

        dialog = ImportNamesDialog(self.controller.store, self)
        applied = 0
        if dialog.exec() == dialog.DialogCode.Accepted:
            applied = dialog.applied
            self.reload()
            self.scan_label.setText(f"Imported {applied} device name{'s' if applied != 1 else ''}")
            self.devices_edited.emit()
        dialog.deleteLater()
        return applied

    # -------------------------------------------------------------- context menu

    def selected_devices(self) -> list[Device]:
        rows = {self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        return [self.model.device_at(r) for r in sorted(rows)]

    def _open_details_at(self, index) -> None:
        if index.column() == COL_KNOWN:  # the star toggles on a click; a quick second click shouldn't open anything
            return
        self.open_details(self.model.device_at(self.proxy.mapToSource(index).row()))

    def open_details(self, device: Device) -> bool:
        """Show the details dialog; returns True if anything was changed."""
        from nookwatch.ui.details_dialog import DeviceDetailsDialog

        dialog = DeviceDetailsDialog(self.controller.store, device.mac, self,
                                       gap=history.watch_gap(self.controller.settings))
        dialog.exec()
        changed = dialog.changed
        dialog.deleteLater()
        if changed:
            self.reload()
            self.devices_edited.emit()
        return changed

    def merge_device(self, device: Device) -> bool:
        from nookwatch.ui.merge_dialog import run_merge

        if run_merge(self, self.controller.store, device.mac):
            self.reload()
            self.devices_edited.emit()
            return True
        return False

    def unmerge_device(self, alias_mac: str) -> bool:
        from nookwatch.ui.merge_dialog import run_unmerge

        if run_unmerge(self, self.controller.store, alias_mac):
            self.reload()
            self.devices_edited.emit()
            return True
        return False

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
            menu.addAction("Details...", lambda: self.open_details(d))
            menu.addAction("Rename", lambda: self._rename(d))
            menu.addAction("Edit notes...", lambda: self._edit_notes(d))
            menu.addSeparator()
            store = self.controller.store
            others = [o for o in self.model.devices() if o.mac != d.mac]
            hints = merge.suggest(d, others)
            for h in hints[:2]:
                menu.addAction(f"Merge into {h.display_name or h.mac} (same name)",
                               lambda h=h: self._merge_into(d, h))
            if others:
                menu.addAction("Merge into...", lambda: self.merge_device(d))
            same = merge.group_of(d, self.model.devices())
            if same:
                menu.addAction(f"Merge devices with the same name ({len(same)})...",
                               lambda: self.merge_same_name(d))
            for alias in store.aliases_of(d.mac):
                menu.addAction(f"Unmerge {alias.alias_mac}", lambda a=alias.alias_mac: self.unmerge_device(a))
            menu.addSeparator()
        menu.addAction("Forget device" + ("s" if len(devices) > 1 else "") + "...", lambda: self._forget(devices))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _rename(self, device: Device) -> None:
        row = self.model.devices().index(device) if device in self.model.devices() else -1
        if row >= 0:
            index = self.proxy.mapFromSource(self.model.index(row, COL_NAME))
            self.table.setCurrentIndex(index)
            self.table.edit(index)

    def _merge_into(self, source: Device, target: Device) -> None:
        answer = QMessageBox.question(
            self, "Merge devices",
            f"Merge {source.display_name or source.mac} ({source.mac}) into {target.display_name or target.mac} "
            f"({target.mac})? {target.display_name or target.mac} keeps its name, notes and history; "
            f"{source.mac} becomes an alias. You can unmerge later.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.controller.store.merge_devices(source.mac, target.mac)
        self.reload()
        self.devices_edited.emit()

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

        text, ok = QInputDialog.getMultiLineText(self, "Notes", f"Notes for {device.display_name or device.mac}:", device.notes)
        if ok:
            self.controller.store.update_device(device.mac, notes=text.strip())
            self.model.refresh_macs([device.mac])

    def _forget(self, devices: list[Device]) -> None:
        names = ", ".join(d.display_name or d.mac for d in devices[:5]) + ("..." if len(devices) > 5 else "")
        answer = QMessageBox.question(
            self, "Forget devices",
            f"Remove {names} from the list? They will show up as new if they are seen again.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            for d in devices:
                self.controller.store.delete_device(d.mac)
            self.reload()
            self.devices_edited.emit()
