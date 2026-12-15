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

    def __call__(self, settings, stop=None):
        self.calls += 1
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
