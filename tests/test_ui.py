"""UI tests: Qt offscreen, scans replaced by a fake sweep (never the real network)."""

import ipaddress
import os
import time
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QEvent, QPoint, QPointF
from PySide6.QtGui import QMouseEvent

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem  # noqa: E402

from nookwatch.core.network import NetworkError, NetworkInfo  # noqa: E402
from nookwatch.core.scanner import ScanResult, Sighting  # noqa: E402
from nookwatch.core.service import ScanCycle  # noqa: E402
from nookwatch.core.settings import Settings  # noqa: E402
from nookwatch.core.storage import Store  # noqa: E402
from nookwatch.ui import models, theme  # noqa: E402
from nookwatch.ui.controller import Controller, ScanRunner  # noqa: E402
from nookwatch.ui.main_window import MainWindow  # noqa: E402

INFO = NetworkInfo("Wi-Fi", "", 10, "aa:aa:aa:00:00:01", "192.168.1.50", "192.168.1.1",
                   ipaddress.IPv4Network("192.168.1.0/24"))
ROUTER = "00:00:00:33:44:01"
PHONE = "da:11:22:33:44:02"
TV = "00:00:00:33:44:10"


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    raise AssertionError("condition not reached")


class FakeSweep:
    def __init__(self):
        self.pairs = [("192.168.1.1", ROUTER), ("192.168.1.20", PHONE), ("192.168.1.100", TV)]
        self.error: Exception | None = None
        self.calls = 0

    def __call__(self, settings, stop=None, named_macs=()):
        self.calls += 1
        self.named_macs = frozenset(named_macs)
        if self.error:
            raise self.error
        now = datetime.now(timezone.utc)
        result = ScanResult("192.168.1.0/24", now, now + timedelta(seconds=2), 254,
                            [Sighting(ip, mac, now, "arp") for ip, mac in self.pairs])
        return ScanCycle(INFO, result)


@pytest.fixture
def env(qapp):
    store = Store()
    sweep = FakeSweep()
    controller = Controller(store, Settings(), runner=ScanRunner(sweep_fn=sweep))
    yield store, sweep, controller
    controller.shutdown()
    store.close()


def scan(controller):
    finished = []
    failed = []
    controller.scan_finished.connect(finished.append)
    controller.scan_failed.connect(failed.append)
    assert controller.scan_now()
    wait_until(lambda: finished or failed)
    return finished[0] if finished else failed[0]


def test_controller_scan_records_results(env):
    store, sweep, controller = env
    outcome = scan(controller)
    assert sorted(outcome.new_devices) == sorted([ROUTER, PHONE, TV])
    assert len(store.devices()) == 3
    assert controller.last_info == INFO


def test_controller_refuses_overlapping_scans(env):
    _store, sweep, controller = env
    assert controller.scan_now()
    assert not controller.scan_now()
    wait_until(lambda: not controller.scanning)


def test_controller_reports_failures(env):
    store, sweep, controller = env
    sweep.error = NetworkError("No active IPv4 network adapter found")
    message = scan(controller)
    assert "adapter" in message
    assert "adapter" in store.last_scan().error


def make_window(env):
    store, sweep, controller = env
    window = MainWindow(controller)
    return window


def test_window_shows_devices_after_scan(env):
    store, sweep, controller = env
    window = make_window(env)
    assert window.model.rowCount() == 0
    assert window.scan_label.text() == "No scans yet"
    window.scan_button.click()
    assert not window.scan_button.isEnabled()
    wait_until(lambda: window.model.rowCount() == 3)
    wait_until(lambda: window.scan_button.isEnabled())
    assert "3 devices answered" in window.scan_label.text()
    assert "via Wi-Fi" in window.scan_label.text()
    assert chip_counts(window) == {"Online": 3, "Offline": 0, "All": 3, "New": 3, "Unknown": 3}
    window.close()


def chip_counts(window):
    return {name: int(chip.text().split()[-1]) for name, chip in window.chips.items()}


def _row_of(model, mac):
    return next(r for r in range(model.rowCount()) if model.device_at(r).mac == mac)


def test_private_mac_badge_and_status(env):
    store, sweep, controller = env
    scan(controller)
    model = models.DeviceTableModel(store)
    model.reload()
    row = _row_of(model, PHONE)
    maker = model.index(row, models.COL_MAKER)
    assert maker.data() == "Private MAC"
    assert "randomised" in maker.data(Qt.ItemDataRole.ToolTipRole)
    status = model.index(row, models.COL_STATUS)
    assert status.data() == "Online"  # the "New" pill is painted by the delegate
    assert status.data(models.DEVICE_ROLE).is_new
    assert "new" in status.data(Qt.ItemDataRole.ToolTipRole)
    assert "XEROX" in model.index(_row_of(model, ROUTER), models.COL_MAKER).data().upper()


def test_inline_editing_writes_to_store(env):
    store, sweep, controller = env
    scan(controller)
    model = models.DeviceTableModel(store)
    model.reload()
    row = _row_of(model, TV)
    edited = []
    model.edited.connect(edited.append)
    assert model.setData(model.index(row, models.COL_NAME), "  Living room TV ")
    assert model.setData(model.index(row, models.COL_OWNER), "Family")
    assert model.setData(model.index(row, models.COL_TYPE), "TV")
    assert model.setData(model.index(row, models.COL_KNOWN), Qt.CheckState.Checked.value,
                         Qt.ItemDataRole.CheckStateRole)
    d = store.device(TV)
    assert (d.name, d.owner, d.type, d.known, d.acknowledged) == ("Living room TV", "Family", "TV", True, True)
    assert edited == [TV] * 4
    assert model.index(row, models.COL_STATUS).data() == "Online"
    assert not model.setData(model.index(row, models.COL_MAC), "x")
    assert model.flags(model.index(row, models.COL_MAC)) & Qt.ItemFlag.ItemIsEditable == Qt.ItemFlag.NoItemFlags


def test_filter_and_sort(env):
    store, sweep, controller = env
    scan(controller)
    store.update_device(ROUTER, name="Router", known=True)
    model = models.DeviceTableModel(store)
    model.reload()
    proxy = models.DeviceFilterProxy()
    proxy.setSourceModel(model)

    proxy.set_text("router")
    assert proxy.rowCount() == 1
    proxy.set_text("private")
    assert proxy.rowCount() == 1
    proxy.set_text("da1122")  # MAC without separators
    assert proxy.rowCount() == 1
    proxy.set_text("")

    proxy.set_status("New")
    assert proxy.rowCount() == 2
    proxy.set_status("Unknown")
    assert proxy.rowCount() == 2
    proxy.set_status("Online")
    assert proxy.rowCount() == 3
    proxy.set_status("All")

    proxy.sort(models.COL_IP, Qt.SortOrder.AscendingOrder)
    ips = [proxy.index(r, models.COL_IP).data() for r in range(proxy.rowCount())]
    assert ips == ["192.168.1.1", "192.168.1.20", "192.168.1.100"]  # numeric, not text order


def test_context_actions(env, monkeypatch):
    store, sweep, controller = env
    window = make_window(env)
    scan(controller)
    devices = [store.device(PHONE)]
    window._acknowledge(devices)
    assert not store.device(PHONE).is_new
    window._set_known([store.device(TV)], True)
    assert store.device(TV).known
    assert chip_counts(window) == {"Online": 3, "Offline": 0, "All": 3, "New": 1, "Unknown": 2}
    window.close()


def test_unknown_maker_is_muted_text(env):
    store, sweep, controller = env
    scan(controller)
    model = models.DeviceTableModel(store)
    model.reload()
    model.device_at(_row_of(model, TV)).vendor = ""
    maker = model.index(_row_of(model, TV), models.COL_MAKER)
    assert maker.data() == "Unknown"
    assert maker.data(Qt.ItemDataRole.ForegroundRole).color().name() == theme.TEXT_MUTED
    assert "not in the bundled" in maker.data(Qt.ItemDataRole.ToolTipRole)
    known_maker = model.index(_row_of(model, ROUTER), models.COL_MAKER)
    assert known_maker.data(Qt.ItemDataRole.ForegroundRole) is None


def test_offline_rows_are_dimmed_and_times_are_relative(env):
    store, sweep, controller = env
    scan(controller)
    model = models.DeviceTableModel(store)
    model.reload()
    row = _row_of(model, TV)
    assert model.index(row, models.COL_NAME).data(Qt.ItemDataRole.ForegroundRole) is None
    assert model.index(row, models.COL_LAST).data() == "just now"
    d = model.device_at(row)
    d.online = False
    d.first_seen = datetime.now(timezone.utc) - timedelta(days=2)
    d.last_seen = datetime.now(timezone.utc) - timedelta(minutes=3)
    assert model.index(row, models.COL_NAME).data(Qt.ItemDataRole.ForegroundRole).color().name() == theme.TEXT_MUTED
    assert model.index(row, models.COL_FIRST).data() == "2 days ago"
    assert model.index(row, models.COL_LAST).data() == "3 min ago"
    assert model.index(row, models.COL_LAST).data(Qt.ItemDataRole.ToolTipRole).startswith("Last seen 20")


def test_chips_filter_the_table(env):
    store, sweep, controller = env
    window = make_window(env)
    scan(controller)
    store.update_device(ROUTER, known=True)
    window.reload()
    assert window.current_filter == "All" and window.chips["All"].isChecked()
    window.chips["New"].click()
    assert window.current_filter == "New" and window.proxy.rowCount() == 2
    window.chips["Unknown"].click()
    assert window.proxy.rowCount() == 2
    window.chips["Online"].click()
    assert window.proxy.rowCount() == 3
    window.chips["Offline"].click()
    assert window.proxy.rowCount() == 0
    window.chips["All"].click()
    assert window.chips["All"].isChecked() and not window.chips["Online"].isChecked()
    window.close()


def test_relative_time_timer_runs_only_while_visible(env):
    window = make_window(env)
    assert not window.time_timer.isActive()
    window.show()
    assert window.time_timer.isActive()
    window.hide()
    assert not window.time_timer.isActive()
    window.close()


def test_star_click_toggles_known(env):
    store, sweep, controller = env
    window = make_window(env)
    scan(controller)
    window.reload()
    window.show()
    delegate = window.table.itemDelegate()

    def click():
        # Marking known drops "New", which re-sorts the Status column, so look the row up each time.
        row = next(r for r in range(window.proxy.rowCount()) if window.proxy.index(r, models.COL_MAC).data() == TV)
        index = window.proxy.index(row, models.COL_KNOWN)
        option = QStyleOptionViewItem()
        option.rect = window.table.visualRect(index)
        pos = QPointF(option.rect.center())
        ev = QMouseEvent(QEvent.Type.MouseButtonRelease, pos, pos, Qt.MouseButton.LeftButton,
                         Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        return delegate.editorEvent(ev, window.proxy, option, index)

    assert click() and store.device(TV).known
    assert click() and not store.device(TV).known
    window.close()


def test_column_layout_is_remembered(env):
    window = make_window(env)
    window.show()
    window.header.resizeSection(models.COL_MAKER, 222)
    window.header.moveSection(window.header.visualIndex(models.COL_OWNER), 2)
    window.table.sortByColumn(models.COL_IP, Qt.SortOrder.DescendingOrder)
    window.close()
    again = make_window(env)
    assert again.header.sectionSize(models.COL_MAKER) == 222
    assert again.header.visualIndex(models.COL_OWNER) == 2
    assert again.header.sortIndicatorSection() == models.COL_IP
    assert again.header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
    again.close()


def test_default_columns_fit_without_horizontal_scrollbar(env):
    window = make_window(env)
    window.resize(1500, 660)  # the offscreen platform's font is wider than Windows', so give it more room
    window.show()
    QCoreApplication.processEvents()
    assert not window.table.horizontalScrollBar().isVisible()
    assert window.header.sectionSize(models.COL_NAME) >= 190
    window.close()


def test_ip_and_mac_columns_never_truncate(env):
    from PySide6.QtGui import QFontMetrics

    window = make_window(env)
    window.resize(900, 500)
    window.show()
    fm = QFontMetrics(window.table.font())
    for col, sample in ((models.COL_IP, "255.255.255.255"), (models.COL_MAC, "00:00:00:00:00:00")):
        need = fm.horizontalAdvance(sample) + 2 * theme.PAD
        assert window.header.sectionSize(col) >= need
        window.header.resizeSection(col, 30)  # dragging narrower snaps back
        assert window.header.sectionSize(col) >= need
    window.close()


def test_truncated_cells_get_a_full_text_tooltip(env, monkeypatch):
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QToolTip

    store, sweep, controller = env
    window = make_window(env)
    scan(controller)
    store.update_device(TV, name="A very long device name that cannot possibly fit in the column")
    window.reload()
    window.show()
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda pos, text, *a: shown.append(text))
    row = next(r for r in range(window.proxy.rowCount()) if window.proxy.index(r, models.COL_MAC).data() == TV)
    index = window.proxy.index(row, models.COL_NAME)
    option = QStyleOptionViewItem()
    option.rect = window.table.visualRect(index)
    option.font = window.table.font()
    ev = QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), QPoint(5, 5))
    delegate = window.table.itemDelegate()
    assert delegate.helpEvent(ev, window.table, option, index)
    assert shown == ["A very long device name that cannot possibly fit in the column"]
    window.close()


def test_status_sort_puts_online_first(env):
    store, sweep, controller = env
    scan(controller)
    store.update_device(ROUTER, known=True)
    model = models.DeviceTableModel(store)
    model.reload()
    model.device_at(_row_of(model, TV)).online = False
    proxy = models.DeviceFilterProxy()
    proxy.setSourceModel(model)
    proxy.sort(models.COL_STATUS, Qt.SortOrder.AscendingOrder)
    macs = [proxy.index(r, models.COL_MAC).data() for r in range(proxy.rowCount())]
    assert macs == [PHONE, ROUTER, TV]  # online+new, online, offline


def _shown_window(env, width=1500):
    window = make_window(env)
    window.resize(width, 660)
    window.show()
    QCoreApplication.processEvents()
    return window


def _widths(window):
    return [window.header.sectionSize(c) for c in range(len(models.COLUMNS))]


def test_resizing_a_column_only_changes_that_column(env):
    window = _shown_window(env)
    before = _widths(window)
    owner_x = window.header.sectionViewportPosition(models.COL_OWNER)
    window.header.resizeSection(models.COL_MAKER, before[models.COL_MAKER] + 120)
    after = _widths(window)
    assert after[models.COL_MAKER] == before[models.COL_MAKER] + 120
    assert [a for i, a in enumerate(after) if i != models.COL_MAKER] == \
        [b for i, b in enumerate(before) if i != models.COL_MAKER]  # Name did not give anything up
    assert window.header.sectionViewportPosition(models.COL_OWNER) == owner_x + 120  # right side moves along
    window.fill_name(grow_only=True)  # what happens on mouse release
    assert _widths(window) == after
    QCoreApplication.processEvents()
    assert window.table.horizontalScrollBar().maximum() == 120  # total is wider than the list now
    window.close()


def test_narrowing_a_column_hands_spare_width_to_name(env):
    window = _shown_window(env)
    before = _widths(window)
    window.header.resizeSection(models.COL_OWNER, before[models.COL_OWNER] - 30)
    window.fill_name(grow_only=True)
    after = _widths(window)
    assert after[models.COL_NAME] == before[models.COL_NAME] + 30
    assert after[models.COL_OWNER] == before[models.COL_OWNER] - 30
    assert window.header.length() == window.table.viewport().width()
    window.close()


def test_window_resize_refits_name_within_its_minimum(env):
    from nookwatch.ui.main_window import NAME_MIN_WIDTH

    window = _shown_window(env, 1500)
    wide_name = window.header.sectionSize(models.COL_NAME)
    window.resize(1700, 660)
    QCoreApplication.processEvents()
    assert window.header.sectionSize(models.COL_NAME) > wide_name
    assert window.header.length() == window.table.viewport().width()
    window.resize(900, 660)
    QCoreApplication.processEvents()
    assert window.header.sectionSize(models.COL_NAME) == NAME_MIN_WIDTH  # never below its minimum
    window.close()


def test_ip_and_mac_fit_with_the_real_stylesheet_and_ignore_narrow_saved_widths(env):
    from nookwatch.ui import state

    app = QApplication.instance()
    app.setStyleSheet(theme.stylesheet())  # the stylesheet sets the font size the columns must be measured with
    try:
        store, sweep, controller = env
        scan(controller)
        store.conn.execute("UPDATE devices SET last_ip = '255.255.255.255' WHERE mac = ?", (TV,))
        store.conn.commit()
        state.save({"widths": {str(models.COL_IP): 40, str(models.COL_MAC): 40}})
        window = _shown_window(env, 1500)
        window.reload()
        QCoreApplication.processEvents()
        delegate = window.table.itemDelegate()
        row = next(r for r in range(window.proxy.rowCount()) if window.proxy.index(r, models.COL_MAC).data() == TV)
        for col in (models.COL_IP, models.COL_MAC):
            index = window.proxy.index(row, col)
            option = QStyleOptionViewItem()
            option.initFrom(window.table)
            option.font = window.table.font()
            option.text = index.data()
            needed = delegate.sizeHint(option, index).width()
            assert window.header.sectionSize(col) >= needed, (col, needed)
        window.header.resizeSection(models.COL_IP, 30)
        assert window.header.sectionSize(models.COL_IP) >= window._min_widths[models.COL_IP]
        window.close()
    finally:
        app.setStyleSheet("")


def test_hover_highlights_the_whole_row(env):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    store, sweep, controller = env
    scan(controller)
    window = _shown_window(env)
    window.reload()
    QCoreApplication.processEvents()
    assert window.table.property("hoverRow") == -1
    pos = QPointF(window.table.visualRect(window.proxy.index(1, models.COL_OWNER)).center())
    move = QMouseEvent(QEvent.Type.MouseMove, pos, pos, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier)
    window.eventFilter(window.table.viewport(), move)
    assert window.table.property("hoverRow") == 1  # a cell hover marks its whole row
    window.eventFilter(window.table.viewport(), QEvent(QEvent.Type.Leave))
    assert window.table.property("hoverRow") == -1
    window.close()


def test_auto_names_are_muted_and_never_edited_into_custom_names(env):
    from nookwatch.core import names as names_mod

    store, sweep, controller = env
    scan(controller)
    store.set_auto_name(TV, "Living-Room-TV", names_mod.MDNS)
    window = make_window(env)
    row = next(r for r in range(window.model.rowCount()) if window.model.device_at(r).mac == TV)
    idx = window.model.index(row, models.COL_NAME)
    assert idx.data(Qt.ItemDataRole.DisplayRole) == "Living-Room-TV"
    assert idx.data(Qt.ItemDataRole.EditRole) == ""  # editor starts from the user's own name
    assert idx.data(Qt.ItemDataRole.ForegroundRole) is not None  # muted
    assert "mDNS" in idx.data(Qt.ItemDataRole.ToolTipRole)
    assert not window.model.setData(idx, "", Qt.ItemDataRole.EditRole)  # no change, nothing stored
    assert store.device(TV).name == ""
    assert window.model.setData(idx, "Telly", Qt.ItemDataRole.EditRole)
    assert idx.data(Qt.ItemDataRole.DisplayRole) == "Telly"
    assert idx.data(Qt.ItemDataRole.ForegroundRole) is None  # custom names are normal text
    assert "Living-Room-TV" in idx.data(Qt.ItemDataRole.ToolTipRole)
    window.proxy.set_text("living-room")  # the filter finds auto names too
    assert window.proxy.rowCount() == 1


def test_import_dialog_previews_and_applies(env):
    from nookwatch.ui.import_dialog import ImportNamesDialog

    store, sweep, controller = env
    scan(controller)
    dialog = ImportNamesDialog(store)
    assert not dialog.apply_button.isEnabled()
    dialog.text.setPlainText(
        f"Device Name\tIP\tMAC\n"
        f"Navis-iPhone\t192.168.1.20\t{PHONE.upper().replace(':', '-')}\n"
        f"Ghost\t192.168.1.99\t00:00:00:99:99:99\n"
        f"Telly\t192.168.1.100\t{TV}\n")
    dialog.refresh_preview()
    assert [(r.status, r.entry.hostname) for r in dialog.rows] == [
        ("new", "Navis-iPhone"), ("new", "Telly"), ("skip", "Ghost")]
    assert dialog.table.rowCount() == 3
    assert "2 new" in dialog.summary.text() and "1 skipped" in dialog.summary.text()
    assert dialog.apply_button.isEnabled()
    assert store.device(PHONE).auto_name == ""  # nothing is written before Apply
    dialog.apply()
    assert dialog.applied == 2
    assert store.device(PHONE).auto_name == "Navis-iPhone" and store.device(PHONE).auto_source == "import"
    dialog.deleteLater()


def test_import_dialog_loads_csv_and_reports_junk(env, tmp_path):
    from nookwatch.ui.import_dialog import ImportNamesDialog

    store, sweep, controller = env
    scan(controller)
    dialog = ImportNamesDialog(store)
    csv_file = tmp_path / "clients.csv"
    csv_file.write_text(f"Hostname,MAC Address,IP Address\nTelly,{TV},192.168.1.100\n", encoding="utf-8")
    assert dialog.load_file(str(csv_file))
    assert [r.entry.hostname for r in dialog.rows] == ["Telly"]
    assert not dialog.load_file(str(tmp_path / "missing.csv"))
    dialog.text.setPlainText("nothing useful here")
    dialog.refresh_preview()
    assert "No hostname" in dialog.summary.text() and not dialog.apply_button.isEnabled()
    dialog.deleteLater()


def test_main_window_import_button_applies_names(env, monkeypatch):
    from nookwatch.ui import import_dialog

    store, sweep, controller = env
    scan(controller)
    window = make_window(env)

    def fake_exec(self):
        self.text.setPlainText(f"Telly 192.168.1.100 {TV}")
        self.apply()
        return self.DialogCode.Accepted

    monkeypatch.setattr(import_dialog.ImportNamesDialog, "exec", fake_exec)
    assert window.import_names() == 1
    row = next(r for r in range(window.model.rowCount()) if window.model.device_at(r).mac == TV)
    assert window.model.index(row, models.COL_NAME).data() == "Telly"
    assert "Imported 1 device name" in window.scan_label.text()


def test_controller_hands_the_named_devices_snapshot_to_the_sweep(env):
    from nookwatch.core import names as names_mod

    store, sweep, controller = env
    scan(controller)
    assert sweep.named_macs == frozenset()
    store.set_auto_name(TV, "Telly", names_mod.MDNS)
    store.update_device(PHONE, name="Phone")
    scan(controller)
    assert sweep.named_macs == {TV, PHONE}


# ---------------------------------------------------------------- details, merge

NEW_PHONE = "da:99:88:77:66:55"


def row_of(window, mac):
    return next(r for r in range(window.model.rowCount()) if window.model.device_at(r).mac == mac)


def test_double_click_opens_details_and_f2_not_double_click_edits(env, monkeypatch):
    from nookwatch.ui import details_dialog

    store, sweep, controller = env
    scan(controller)
    window = make_window(env)
    opened = []
    monkeypatch.setattr(details_dialog.DeviceDetailsDialog, "exec", lambda self: opened.append(self.mac) or 0)
    proxy_index = window.proxy.mapFromSource(window.model.index(row_of(window, TV), models.COL_NAME))
    window.table.doubleClicked.emit(proxy_index)
    assert opened == [TV]
    star = window.proxy.mapFromSource(window.model.index(row_of(window, TV), models.COL_KNOWN))
    window.table.doubleClicked.emit(star)
    assert opened == [TV]  # the star column never opens details
    from PySide6.QtWidgets import QAbstractItemView
    assert window.table.editTriggers() == QAbstractItemView.EditTrigger.EditKeyPressed


def test_details_dialog_edits_and_shows_names_and_aliases(env):
    from nookwatch.core import names as names_mod
    from nookwatch.ui.details_dialog import DeviceDetailsDialog

    store, sweep, controller = env
    scan(controller)
    store.set_auto_name(TV, "Living-Room-TV", names_mod.MDNS)
    dialog = DeviceDetailsDialog(store, TV)
    assert dialog.title.text() == "Living-Room-TV"
    assert "mDNS" in dialog.auto_name.text() and dialog.name.text() == ""
    assert dialog.name.placeholderText() == "Living-Room-TV"
    assert dialog.alias_box.isHidden() is False  # other devices exist, so merging is offered
    assert dialog.alias_list.isHidden()
    dialog.name.setText("Telly")
    dialog.owner.setText("Navi")
    dialog.type.setCurrentText("TV")
    dialog.known.setChecked(True)
    dialog.notes.setPlainText("hall")
    dialog.save()
    d = store.device(TV)
    assert (d.name, d.owner, d.type, d.known, d.notes, d.auto_name) == ("Telly", "Navi", "TV", True, "hall",
                                                                       "Living-Room-TV")
    assert dialog.changed
    dialog.deleteLater()


def test_merge_flow_from_the_window(env, monkeypatch):
    from nookwatch.ui import merge_dialog
    from nookwatch.ui.details_dialog import DeviceDetailsDialog

    store, sweep, controller = env
    scan(controller)
    sweep.pairs.append(("192.168.1.77", NEW_PHONE))
    scan(controller)
    store.update_device(PHONE, name="Navi's phone", notes="keep me")
    window = make_window(env)
    newcomer = window.model.device_at(row_of(window, NEW_PHONE))

    def pick_phone(self):
        assert self.source.mac == NEW_PHONE and self.list.count() == 3
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == PHONE:
                self.list.setCurrentRow(i)
        self.accept()
        return self.DialogCode.Accepted

    monkeypatch.setattr(merge_dialog.MergeDialog, "exec", pick_phone)
    assert window.merge_device(newcomer)
    assert window.model.rowCount() == 3
    d = store.device(PHONE)
    assert d.name == "Navi's phone" and d.notes == "keep me" and d.last_ip == "192.168.1.20"  # seen together: own MAC wins
    assert store.aliases() == {NEW_PHONE: PHONE}

    dialog = DeviceDetailsDialog(store, PHONE)
    assert dialog.alias_list.count() == 1 and NEW_PHONE in dialog.alias_list.item(0).text()
    assert not dialog.alias_list.isHidden()
    monkeypatch.setattr(merge_dialog, "run_unmerge", lambda parent, st, mac, ask=True: st.unmerge(mac) and True)
    import nookwatch.ui.details_dialog as dd
    monkeypatch.setattr(dd, "run_unmerge", merge_dialog.run_unmerge)
    dialog.unmerge_selected()
    assert store.aliases() == {} and store.device(NEW_PHONE) is not None
    dialog.deleteLater()


def test_merge_dialog_hints_come_first_and_filter_works(env):
    from nookwatch.core import names as names_mod
    from nookwatch.ui.merge_dialog import MergeDialog

    store, sweep, controller = env
    scan(controller)
    sweep.pairs.append(("192.168.1.77", NEW_PHONE))
    scan(controller)
    store.set_auto_name(PHONE, "Navis-iPhone", names_mod.MDNS)
    store.set_auto_name(NEW_PHONE, "Navis iPhone", names_mod.MDNS)
    devices = {d.mac: d for d in store.devices()}
    from nookwatch.core import merge
    others = [d for d in devices.values() if d.mac != NEW_PHONE]
    # Both phones are online here, so no automatic hint; offer one explicitly to test ordering.
    dialog = MergeDialog(devices[NEW_PHONE], others, hints=[devices[PHONE]])
    assert dialog.list.item(0).data(Qt.ItemDataRole.UserRole) == PHONE
    assert dialog.list.item(0).text().startswith("Suggested")
    dialog.search.setText("192.168.1.100")
    visible = [dialog.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(dialog.list.count())
               if not dialog.list.item(i).isHidden()]
    assert visible == [TV]
    assert merge.suggest(devices[NEW_PHONE], others) == []  # both online: never suggested
    dialog.deleteLater()


def test_context_hint_merge_asks_for_confirmation(env, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    store, sweep, controller = env
    scan(controller)
    sweep.pairs.append(("192.168.1.77", NEW_PHONE))
    scan(controller)
    window = make_window(env)
    source = window.model.device_at(row_of(window, NEW_PHONE))
    target = window.model.device_at(row_of(window, PHONE))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    window._merge_into(source, target)
    assert store.aliases() == {}  # nothing happens without a yes
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window._merge_into(source, target)
    assert store.aliases() == {NEW_PHONE: PHONE}


# ---------------------------------------------------------------- history

def test_details_dialog_shows_online_history(env):
    from nookwatch.ui.details_dialog import DeviceDetailsDialog

    store, sweep, controller = env
    t0 = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
    pairs = [("192.168.1.100", TV)]
    for minutes, present in ((0, True), (5, True), (10, False), (15, False), (20, False), (60 * 24 * 2, True)):
        sightings = [Sighting(ip, mac, t0 + timedelta(minutes=minutes), "arp") for ip, mac in pairs] if present else []
        result = ScanResult("192.168.1.0/24", t0 + timedelta(minutes=minutes), t0 + timedelta(minutes=minutes, seconds=2),
                            254, sightings)
        store.apply_scan(result, offline_after=3)
    now = t0 + timedelta(days=2, minutes=30)
    dialog = DeviceDetailsDialog(store, TV, clock=lambda: now)
    view = dialog.history
    assert view.days == 7
    assert view.sessions.count() == 2
    assert "to now" in view.sessions.item(0).text() and "online" in view.sessions.item(0).text()  # newest first
    assert "5 min" in view.sessions.item(1).text()
    assert len(view.timeline.slices) == 7 and sum(1 for d in view.timeline.slices if d.segments) >= 2
    assert "Online" in view.summary.text()
    view.range.setCurrentIndex(1)
    assert view.days == 30 and len(view.timeline.slices) == 30 and view.timeline.row_height() < 12
    view.timeline.resize(480, view.timeline.sizeHint().height())
    assert not view.timeline.grab().isNull()  # paints without errors
    dialog.deleteLater()


def test_history_view_with_nothing_recorded(env):
    from nookwatch.ui.history_view import HistoryView

    store, sweep, controller = env
    scan(controller)
    store.prune(1, now=datetime.now(timezone.utc) + timedelta(days=5))  # nothing ended, nothing removed
    view = HistoryView(store, "00:00:00:00:00:99")
    assert view.sessions.item(0).text().startswith("No online time") and "Not seen" in view.summary.text()


def test_settings_dialog_has_retention_and_name_lookups(qapp):
    from nookwatch.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings(history_retention_days=45, mdns_enabled=False), False, list_adapters=lambda: [])
    assert dialog.retention.value() == 45 and not dialog.mdns.isChecked() and dialog.netbios.isChecked()
    dialog.retention.setValue(120)
    dialog.netbios.setChecked(False)
    out = Settings()
    dialog.apply_to(out)
    assert (out.history_retention_days, out.mdns_enabled, out.netbios_enabled) == (120, False, False)
    dialog.deleteLater()
