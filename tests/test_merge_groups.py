import os
from datetime import timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402

from nookwatch.core import merge, names  # noqa: E402
from nookwatch.core.storage import Store  # noqa: E402
from tests.test_storage import LAPTOP, ROUTER, FakeLookup, T0, result  # noqa: E402

A, B, C = "da:aa:aa:00:00:01", "da:bb:bb:00:00:02", "da:cc:cc:00:00:03"


@pytest.fixture
def store():
    s = Store()
    s.apply_scan(result(("192.168.1.10", A), ("192.168.1.11", B), ("192.168.1.12", C), ("192.168.1.1", ROUTER),
                        ("192.168.1.5", LAPTOP), at=T0), lookup=FakeLookup())
    for mac in (A, B, C):
        s.set_auto_name(mac, "realme-5-Pro", names.IMPORT)
    # only C is online now: A and B went away (one private MAC per SSID)
    for minutes in (5, 10, 15):
        s.apply_scan(result(("192.168.1.12", C), ("192.168.1.1", ROUTER), ("192.168.1.5", LAPTOP),
                            at=T0 + timedelta(minutes=minutes)), lookup=FakeLookup(), offline_after=2)
    yield s
    s.close()


def macs(group):
    return sorted(d.mac for d in group)


def test_groups_share_a_name_and_need_two_devices_and_a_private_mac(store):
    groups = merge.name_groups(store.devices())
    assert len(groups) == 1 and macs(groups[0]) == sorted([A, B, C])
    store.update_device(B, name="Navi's phone")  # a custom name moves it out of the group
    assert macs(merge.name_groups(store.devices())[0]) == sorted([A, C])
    store.update_device(C, name="Other")
    assert merge.name_groups(store.devices()) == []  # one left: no group


def test_generated_names_do_not_group_and_short_names_are_ignored(store):
    store.set_auto_name(ROUTER, "Router (192.168.1.1)", names.GATEWAY)
    store.set_auto_name(LAPTOP, "Router (192.168.1.1)", names.GATEWAY)
    store.set_auto_name(A, "TV", names.IMPORT)
    store.set_auto_name(B, "TV", names.IMPORT)
    store.update_device(C, name="Solo")
    assert merge.name_groups(store.devices()) == []


def test_name_comparison_ignores_case_and_punctuation(store):
    store.set_auto_name(B, "Realme 5 pro", names.IMPORT)
    store.set_auto_name(A, "REALME-5-PRO", names.IMPORT)
    assert len(merge.name_groups(store.devices())[0]) == 3


def test_group_of_and_choose_main(store):
    devices = store.devices()
    d = next(x for x in devices if x.mac == A)
    assert macs(merge.group_of(d, devices)) == sorted([A, B, C])
    assert merge.group_of(next(x for x in devices if x.mac == LAPTOP), devices) == []
    # nothing set by the user: the oldest wins; known / named / noted devices beat age
    first = merge.choose_main(merge.group_of(d, devices))
    assert first.mac in (A, B, C)
    store.update_device(C, known=True)
    assert merge.choose_main(merge.group_of(d, store.devices())).mac == C
    store.update_device(B, owner="Navi")
    store.update_device(C, known=False)
    assert merge.choose_main(merge.group_of(d, store.devices())).mac == B


def test_merge_many_folds_everything_into_the_target(store):
    assert store.merge_many(C, [A, B, C, "ff:ff:ff:ff:ff:01"]) == 2
    assert sorted(store.aliases()) == [A, B] and set(store.aliases().values()) == {C}
    assert [d.mac for d in store.devices() if d.private_mac] == [C]
    assert merge.name_groups(store.devices()) == []


# ---------------------------------------------------------------- UI

def test_group_dialog_defaults_and_unticking(qapp_for_groups, store):
    from nookwatch.ui.merge_group_dialog import MergeGroupDialog

    dialog = MergeGroupDialog(merge.name_groups(store.devices()))
    assert dialog.table.rowCount() == 3 and dialog.merge_button.isEnabled()
    assert dialog.merge_button.text() == "Merge 3 devices"
    assert dialog.warning.isHidden()  # only one is online
    assert dialog.main_box.count() == 3
    first_row = next(r for r in range(3) if dialog.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == A)
    dialog.table.item(first_row, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.main_box.count() == 2 and dialog.merge_button.text() == "Merge 2 devices"
    for r in range(3):
        dialog.table.item(r, 0).setCheckState(Qt.CheckState.Unchecked)
    assert not dialog.merge_button.isEnabled()
    dialog.accept()
    assert dialog.target_mac == ""  # nothing selected: nothing happens
    dialog.deleteLater()


def test_group_dialog_warns_when_several_are_online(qapp_for_groups, store):
    from nookwatch.ui.merge_group_dialog import MergeGroupDialog

    store.apply_scan(result(("192.168.1.10", A), ("192.168.1.12", C), at=T0 + timedelta(minutes=20)),
                     lookup=FakeLookup())
    dialog = MergeGroupDialog(merge.name_groups(store.devices()))
    assert not dialog.warning.isHidden() and "2 of these are online" in dialog.warning.text()
    dialog.deleteLater()


def test_window_button_and_flow(qapp_for_groups, store, monkeypatch):
    from nookwatch.core.settings import Settings
    from nookwatch.ui import merge_group_dialog
    from nookwatch.ui.controller import Controller
    from nookwatch.ui.main_window import MainWindow

    window = MainWindow(Controller(store, Settings()))
    window.reload()
    assert window.duplicates_button.text() == "Merge duplicates (2)" and not window.duplicates_button.isHidden()
    seen = {}

    def fake_exec(self):
        seen["members"] = sorted(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(3))
        self.accept()
        return self.DialogCode.Accepted

    monkeypatch.setattr(merge_group_dialog.MergeGroupDialog, "exec", fake_exec)
    assert store.aliases() == {}  # nothing is merged by merely having duplicates
    assert window.merge_same_name() == 2
    assert seen["members"] == sorted([A, B, C]) and len(store.aliases()) == 2
    assert window.duplicates_button.isHidden()
    assert "Merged 2 devices" in window.scan_label.text()
    window.close()


@pytest.fixture
def qapp_for_groups():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
