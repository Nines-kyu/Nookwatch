"""Tray app behaviour: scheduling, alerts, tray/window, settings. Offscreen Qt, fake sweep, fake registry."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtGui import QCloseEvent  # noqa: E402

from nookwatch.core.network import NetworkError  # noqa: E402
from nookwatch.core.settings import Settings  # noqa: E402
from nookwatch.core.storage import Store  # noqa: E402
from nookwatch.ui import tray as tray_mod  # noqa: E402
from nookwatch.ui.app import NookwatchApp  # noqa: E402
from nookwatch.ui.controller import ScanRunner  # noqa: E402
from nookwatch.ui.settings_dialog import AUTO, SettingsDialog  # noqa: E402
from tests.test_autostart import FakeRunKey  # noqa: E402
from tests.test_ui import PHONE, ROUTER, TV, FakeSweep, qapp, wait_until  # noqa: E402,F401


@pytest.fixture
def app_env(qapp):  # noqa: F811
    store = Store()
    sweep = FakeSweep()
    settings = Settings(scan_interval_minutes=7)
    saved = []
    run_key = FakeRunKey()
    app = NookwatchApp(store, settings, runner=ScanRunner(sweep_fn=sweep), tray_supported=True,
                       save_settings=saved.append, run_key=run_key)
    yield app, store, sweep, saved, run_key
    app.timer.stop()
    app.controller.shutdown()
    if app.window is not None:
        app.window.quitting = True
        app.window.close()
    if app.tray:
        app.tray.hide()
    store.close()


def run_scan(app):
    done = []
    app.controller.scan_finished.connect(done.append)
    app.controller.scan_failed.connect(done.append)
    app.start(first_scan_delay_ms=0)
    wait_until(lambda: done)


def test_first_scan_alerts_and_rearms_timer(app_env):
    app, store, sweep, *_ = app_env
    run_scan(app)
    assert sweep.calls == 1
    title, body = app.last_alert
    assert title == "3 new devices on your network"
    assert "Private MAC" in body
    assert app.timer.isActive() and app.timer.interval() == 7 * 60_000
    assert "3 devices online, 3 new" in app.tray.toolTip()


def test_alert_once_per_device(app_env):
    app, store, sweep, *_ = app_env
    run_scan(app)
    app.last_alert = None
    run_scan(app)
    assert app.last_alert is None  # same devices: no second toast

    sweep.pairs.append(("192.168.1.42", "00:00:00:00:00:42"))
    run_scan(app)
    title, body = app.last_alert
    assert title == "New device on your network" and "192.168.1.42" in body


def test_known_devices_never_alert(app_env):
    app, store, sweep, *_ = app_env
    sweep.pairs = [("192.168.1.1", ROUTER)]
    run_scan(app)
    app.last_alert = None
    store.update_device(ROUTER, known=True)
    sweep.pairs.append(("192.168.1.100", TV))
    run_scan(app)
    title, body = app.last_alert
    assert "00:00:00:33:44:10" in body and ROUTER not in body


def test_muted_notifications_are_still_claimed(app_env):
    app, store, sweep, *_ = app_env
    app.settings.notify_new_devices = False
    run_scan(app)
    assert app.last_alert is None
    app.settings.notify_new_devices = True
    run_scan(app)
    assert app.last_alert is None  # no replay of devices seen while muted


def test_failed_scan_rearms_timer_and_shows_error(app_env):
    app, store, sweep, *_ = app_env
    sweep.error = NetworkError("No active IPv4 network adapter found")
    run_scan(app)
    assert app.timer.isActive()
    assert "last scan failed" in app.tray.toolTip()


def test_tray_badge_tracks_pending(app_env, monkeypatch):
    app, store, sweep, *_ = app_env
    states = []
    monkeypatch.setattr(app.tray, "set_pending", states.append)
    run_scan(app)
    assert states[-1] == 3
    window = app.ensure_window()
    window._set_known([store.device(d) for d in (ROUTER, PHONE, TV)], True)
    assert states[-1] == 0


def test_window_is_created_lazily_and_closes_to_tray(app_env):
    app, *_ = app_env
    assert app.window is None
    app.show_window()
    w = app.window
    assert w.isVisible()
    event = QCloseEvent()
    w.closeEvent(event)
    assert not event.isAccepted() and not w.isVisible()

    app.settings.close_to_tray = False
    app.show_window()
    event = QCloseEvent()
    w.closeEvent(event)
    assert event.isAccepted()


def test_minimise_hides_to_tray(app_env):
    app, *_ = app_env
    app.show_window()
    w = app.window
    w.showMinimized()
    w.changeEvent(QEvent(QEvent.Type.WindowStateChange))
    wait_until(lambda: not w.isVisible())


def test_alert_click_opens_new_filter(app_env):
    app, *_ = app_env
    run_scan(app)
    app.tray.alert_clicked.emit()
    assert app.window.isVisible()
    assert app.window.current_filter == "New"
    assert app.window.chips["New"].isChecked()


def test_settings_dialog_applies_saves_and_toggles_autostart(app_env):
    app, store, sweep, saved, run_key = app_env
    dialog = SettingsDialog(app.settings, autostart_enabled=False, list_adapters=lambda: [])
    assert dialog.adapter.currentText() == AUTO
    dialog.interval.setValue(15)
    dialog.offline_after.setValue(5)
    dialog.subnet.setText("192.168.1.7/24")
    dialog.start_with_windows.setChecked(True)
    app.apply_settings_dialog(dialog)
    assert app.settings.scan_interval_minutes == 15
    assert app.settings.offline_after_missed == 5
    assert app.settings.subnet_override == "192.168.1.0/24"
    assert app.settings.adapter_override == ""
    assert saved == [app.settings]
    assert "--minimized" in run_key.values["Nookwatch"]
    assert app.timer.isActive() and app.timer.interval() == 15 * 60_000
    assert app.controller.settings is app.settings

    dialog = SettingsDialog(app.settings, autostart_enabled=True, list_adapters=lambda: [])
    dialog.start_with_windows.setChecked(False)
    app.apply_settings_dialog(dialog)
    assert run_key.values == {}


def test_settings_dialog_rejects_bad_subnet(qapp):  # noqa: F811
    dialog = SettingsDialog(Settings(), autostart_enabled=False, list_adapters=lambda: [])
    dialog.subnet.setText("192.168.1.300/24")
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert not ok.isEnabled() and dialog.subnet_error.text()
    dialog.subnet.setText("")
    assert ok.isEnabled()


def test_alert_message_summarises_many(qapp):  # noqa: F811
    store = Store()
    from datetime import datetime, timezone

    from nookwatch.core.scanner import ScanResult, Sighting

    now = datetime.now(timezone.utc)
    sightings = [Sighting(f"192.168.1.{i}", f"00:00:00:00:00:{i:02x}", now, "arp") for i in range(1, 7)]
    store.apply_scan(ScanResult("x", now, now, 254, sightings), lookup=lambda macs: {m: "" for m in macs})
    title, body = tray_mod.alert_message(store.devices())
    assert title == "6 new devices on your network"
    assert body.splitlines()[-1] == "and 3 more"
    assert "Unknown maker" in body
    store.close()
