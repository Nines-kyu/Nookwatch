"""UI tests: Qt offscreen, scans replaced by a fake sweep (never the real network)."""

import ipaddress
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from nookwatch.core.network import NetworkError, NetworkInfo  # noqa: E402
from nookwatch.core.scanner import ScanResult, Sighting  # noqa: E402
from nookwatch.core.service import ScanCycle  # noqa: E402
from nookwatch.core.settings import Settings  # noqa: E402
from nookwatch.core.storage import Store  # noqa: E402
from nookwatch.ui import models  # noqa: E402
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
    assert window.counts_label.text() == "3 online / 3 devices / 3 new"
    window.close()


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
    assert maker.data(Qt.ItemDataRole.FontRole).italic()
    assert "randomised" in maker.data(Qt.ItemDataRole.ToolTipRole)
    assert model.index(row, models.COL_STATUS).data() == "Online • New"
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
    proxy.set_status("Not known")
    assert proxy.rowCount() == 2
    proxy.set_status("Offline")
    assert proxy.rowCount() == 0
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
    assert window.counts_label.text().endswith("/ 1 new")
    window.close()
