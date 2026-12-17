"""Render the README screenshots from a throw-away database of made-up devices.

    uv run python scripts/screenshots.py            # writes docs/images/*.png

Never touches the real data: NOOKWATCH_DATA_DIR points at a temporary folder before anything is
opened, and the script refuses to run if it ends up anywhere else. Names, MACs and addresses are
invented (real vendor prefixes only, so the Maker column reads naturally). The windows are rendered by
the real app on the native Windows style, grabbed widget by widget so no desktop shows through.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"

TMP = Path(tempfile.mkdtemp(prefix="nookwatch-shots-"))
os.environ["NOOKWATCH_DATA_DIR"] = str(TMP)

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from nookwatch.core import names, paths  # noqa: E402
from nookwatch.core.scanner import ScanResult, Sighting  # noqa: E402
from nookwatch.core.settings import Settings  # noqa: E402
from nookwatch.core.storage import Store  # noqa: E402
from nookwatch.core.win32 import AdapterInfo  # noqa: E402
from nookwatch.ui import theme  # noqa: E402
from nookwatch.ui.controller import Controller  # noqa: E402
from nookwatch.ui.details_dialog import DeviceDetailsDialog  # noqa: E402
from nookwatch.ui.import_dialog import ImportNamesDialog  # noqa: E402
from nookwatch.ui.main_window import MainWindow  # noqa: E402
from nookwatch.ui.settings_dialog import SettingsDialog  # noqa: E402
from nookwatch.ui.tray import app_icon  # noqa: E402

NETWORK = "192.168.1.0/24"
STEP = 10  # minutes between the made-up scans
HOURS = 72

# (key, vendor prefix, suffix, ip) - the prefixes are real IEEE vendor blocks, the rest is invented.
MACS = {
    "router": ("00:0a:eb", "5e:2a:91", "192.168.1.1"),
    "pc": ("00:06:5b", "3a:7c:d2", "192.168.1.20"),
    "tv": ("00:1c:62", "48:b1:07", "192.168.1.31"),
    "maya_old": ("da:7c:22", "90:3d:02", "192.168.1.42"),
    "maya_new": ("da:4e:11", "6a:2b:01", "192.168.1.43"),
    "guest": ("d6:91:0c", "f3:58:77", "192.168.1.57"),
    "echo": ("00:71:47", "c4:19:e8", "192.168.1.33"),
    "ps5": ("00:04:1f", "2d:60:b3", "192.168.1.34"),
    "printer": ("3c:2a:f4", "81:0e:5a", "192.168.1.40"),
    "laptop": ("00:03:93", "a7:14:2c", "192.168.1.25"),
    "tablet": ("00:00:f0", "19:b6:e4", "192.168.1.61"),
    "plug": ("00:4b:12", "7d:03:ab", "192.168.1.36"),
    "unknown": ("00:4b:12", "e2:94:50", "192.168.1.66"),
    "cam": ("00:1a:11", "0b:f8:36", "192.168.1.38"),
    "hue": ("00:17:88", "c9:22:4d", "192.168.1.37"),
    "work": ("00:68:eb", "55:a0:13", "192.168.1.27"),
    "switch": ("04:03:d6", "36:ee:78", "192.168.1.35"),
}
MAC = {k: f"{p}:{s}" for k, (p, s, _ip) in MACS.items()}
IP = {k: ip for k, (_p, _s, ip) in MACS.items()}


def evening(hour: int) -> bool:
    return 18 <= hour < 23


def daytime(hour: int) -> bool:
    return 8 <= hour < 23


def present(key: str, m: int, hour: int) -> bool:
    """Is the device answering `m` minutes before now (local `hour`)?"""
    if key in ("router", "pc", "echo", "plug", "cam", "hue"):
        return True
    if key == "tv":
        return evening(hour) or m <= 45
    if key == "maya_old":
        return m > 1700 and daytime(hour)
    if key == "maya_new":
        return m <= 1700 and (daytime(hour) or m <= 45)
    if key == "guest":
        return m <= 25
    if key == "ps5":
        return evening(hour) and m > 180
    if key == "printer":
        return 2500 <= m <= 2540 or 900 <= m <= 915
    if key == "laptop":
        return m <= 2000 and daytime(hour)
    if key == "tablet":
        return m <= 130
    if key == "unknown":
        return m <= 18
    if key == "work":
        return 1500 < m < 4000 and 9 <= hour < 17
    if key == "switch":
        return 3000 <= m <= 3100
    raise KeyError(key)


def fill(store: Store, now: datetime) -> None:
    start = now - timedelta(hours=HOURS)
    scans = int(HOURS * 60 / STEP)
    for i in range(scans + 1):
        at = start + timedelta(minutes=STEP * i)
        m = int((now - at).total_seconds() // 60)
        hour = at.astimezone().hour
        sightings = [Sighting(IP[k], MAC[k], at, "arp") for k in MAC if present(k, m, hour)]
        store.apply_scan(
            ScanResult(NETWORK, at, at + timedelta(seconds=4), 254, sightings), offline_after=3,
        )

    def label(key, name="", owner="", type="", known=False, notes=""):
        store.update_device(MAC[key], name=name, owner=owner, type=type, known=known, notes=notes)

    label("router", "Home router", type="Router", known=True)
    label("pc", type="PC", known=True)
    store.set_auto_name(MAC["pc"], "This PC (DESKTOP-SAMPLE)", names.THIS_PC)
    label("tv", "Living room TV", type="TV", known=True)
    label("maya_old", "Maya's iPhone", owner="Maya", type="Phone", known=True,
          notes="Uses a private Wi-Fi address that changed after an update.")
    label("guest", "Guest phone", type="Phone")
    label("echo", "Kitchen Echo", type="Smart device", known=True)
    label("ps5", "PlayStation 5", type="Console", known=True)
    label("printer", "Home printer", type="Printer", known=True)
    label("laptop", "Alex's laptop", owner="Alex", type="Laptop", known=True)
    store.set_auto_name(MAC["tablet"], "Galaxy-Tab-S8", names.MDNS)
    label("plug", "Hallway smart plug", type="Smart device", known=True)
    label("cam", "Front door camera", type="Camera", known=True)
    label("hue", "Hue bridge", type="Smart device", known=True)
    label("work", "Work laptop", owner="Alex", type="Laptop", known=True)
    label("switch", "Nintendo Switch", type="Console", known=True)
    # Maya's phone got a new private address: fold it into the named device, so the details show both.
    store.merge_devices(MAC["maya_new"], MAC["maya_old"])
    # One device that is unknown but was looked at already (shows under Unknown, not under New).
    store.acknowledge([MAC["tablet"]])
    store.set_auto_name(MAC["tablet"], "Galaxy-Tab-S8", names.MDNS)


ROUTER_LIST = f"""Hostname\tIP address\tMAC address\tConnected for\tInterface
Galaxy-Tab-S8\t{IP['tablet']}\t{MAC['tablet'].upper().replace(':', '-')}\t00:42:10\tWLAN 5GHz
Hall-Plug\t{IP['plug']}\t{MAC['plug'].upper().replace(':', '-')}\t2 days 3 hours\tWLAN 2.4GHz
Guest-Phone\t{IP['guest']}\t{MAC['guest'].upper().replace(':', '-')}\t00:18:55\tWLAN 5GHz
Living-Room-TV\t{IP['tv']}\t{MAC['tv'].upper().replace(':', '-')}\t06:12:09\tLAN1
Printer-Brother\t{IP['printer']}\t{MAC['printer'].upper().replace(':', '-')}\tPermanent\tLAN2
Garage-Door\t192.168.1.90\t00-4B-12-AA-BB-CC\t01:02:03\tWLAN 2.4GHz
"""


def grab(widget, name: str) -> None:
    widget.show()
    # The real mouse pointer must not light up a row or button in the picture.
    for w in [widget, *widget.findChildren(QWidget)]:
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    QCoreApplication.processEvents()
    for _ in range(3):
        QApplication.processEvents()
    pm = widget.grab()
    path = OUT / name
    pm.save(str(path), "PNG")
    print(f"{path.relative_to(ROOT)}  {pm.width()}x{pm.height()}  {path.stat().st_size // 1024} KB")


def main() -> int:
    if paths.data_dir() != TMP:
        print("refusing to run: the data folder is not the temporary one", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    store = Store()
    try:
        fill(store, now)
        qapp = QApplication(sys.argv[:1])
        qapp.setApplicationName("Nookwatch")
        theme.apply(qapp)
        qapp.setWindowIcon(app_icon())

        settings = Settings()
        controller = Controller(store, settings)
        window = MainWindow(controller)
        window.setWindowIcon(app_icon())
        window.resize(1240, 920)
        window.move(40, 40)
        window.show()
        grab(window, "main-window.png")

        window.show_new_only()
        window.resize(1240, 330)
        grab(window, "new-devices.png")

        dialog = DeviceDetailsDialog(store, MAC["maya_old"], window)
        grab(dialog, "device-details.png")
        dialog.reject()

        imp = ImportNamesDialog(store, window)
        imp.text.setPlainText(ROUTER_LIST)
        imp.refresh_preview()
        grab(imp, "import-names.png")
        imp.reject()

        adapters = [AdapterInfo(1, "Wi-Fi", "Wireless adapter", MAC["pc"], IP["pc"], 24, IP["router"], 25, True, 71)]
        sd = SettingsDialog(settings, False, list_adapters=lambda: adapters, parent=window)
        grab(sd, "settings.png")
        sd.reject()

        window.quitting = True
        window.close()
        controller.shutdown()
    finally:
        store.close()
        shutil.rmtree(TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
