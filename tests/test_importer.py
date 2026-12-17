from datetime import datetime, timezone

from nookwatch.core import importer, names
from nookwatch.core.importer import CHANGED, NEW, SKIP, ImportEntry, normalise_mac, parse_csv, parse_text
from nookwatch.core.storage import Device, Store


def triples(entries):
    return [(e.hostname, e.ip, e.mac) for e in entries]


def test_normalise_mac_accepts_any_separator_and_case():
    for text in ("AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff", "AABB.CCDD.EEFF", "aabbccddeeff", "AA BB CC DD EE FF"):
        assert normalise_mac(text) == "aa:bb:cc:dd:ee:ff"
    for bad in ("", "aa:bb:cc", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "gg:bb:cc:dd:ee:ff", "hello"):
        assert normalise_mac(bad) == ""


# What a ZTE-style DHCP client table looks like once it has been select-all/copied from the browser.
ZTE_TABLE = """\
Device Name\tIP Address\tMAC Address\tLease Time Remaining\tInterface
Navis-iPhone\t192.168.254.101\tDA-11-22-33-44-55\t23:41:10\tWLAN 5GHz
android-9f8e7d6c5b4a3210\t192.168.254.102\t3C:22:FB:00:00:03\t1 day 2 hours\tWLAN 2.4GHz
DESKTOP-4K2L9QP\t192.168.254.103\taabb.ccdd.eeff\t00:12:55\tLAN1
Unknown\t192.168.254.104\t00:11:22:33:44:66\tPermanent\tLAN2
"""


def test_tab_separated_router_table_with_header_and_noise():
    assert triples(parse_text(ZTE_TABLE)) == [
        ("Navis-iPhone", "192.168.254.101", "da:11:22:33:44:55"),
        ("android-9f8e7d6c5b4a3210", "192.168.254.102", "3c:22:fb:00:00:03"),
        ("DESKTOP-4K2L9QP", "192.168.254.103", "aa:bb:cc:dd:ee:ff"),
    ]  # "Unknown" is not a name; the header row yields nothing


def test_messy_free_form_lines():
    text = """
    DHCP Clients (3)  ----------------
    1.  Living-Room-TV   192.168.254.110   0a:1b:2c:3d:4e:5f   Active   Wireless
    * HP-LaserJet.lan | 192.168.254.120 | 00-0A-0B-0C-0D-0E | static
    hostname: Navi's Laptop  ip: 192.168.254.130
    192.168.254.140 ,, 11:22:33:44:55:66 , "Kitchen Echo" , 86400
    totally unrelated sentence with no addresses
    """
    assert triples(parse_text(text)) == [
        ("Living-Room-TV", "192.168.254.110", "0a:1b:2c:3d:4e:5f"),
        ("HP-LaserJet", "192.168.254.120", "00:0a:0b:0c:0d:0e"),
        ("Navi's Laptop", "192.168.254.130", ""),
        ("Kitchen Echo", "192.168.254.140", "11:22:33:44:55:66"),
    ]


def test_one_cell_per_line_table():
    text = "Navis-iPhone\n192.168.254.101\nDA:11:22:33:44:55\nPrinter\nAA:BB:CC:00:00:01\nTablet\n192.168.254.9\n"
    assert triples(parse_text(text)) == [
        ("Navis-iPhone", "192.168.254.101", "da:11:22:33:44:55"),
        ("Printer", "", "aa:bb:cc:00:00:01"),
        ("Tablet", "192.168.254.9", ""),
    ]


def test_rows_without_a_name_or_address_are_ignored():
    assert parse_text("192.168.254.5 aa:bb:cc:dd:ee:ff\n\n   \n") == []
    assert parse_text("onlyname\n") == []
    assert parse_text("999.1.1.1 host-x\n") == []


def test_bad_ips_are_not_taken_as_addresses():
    assert triples(parse_text("box 300.1.1.1 aa:bb:cc:dd:ee:01")) == [("box", "", "aa:bb:cc:dd:ee:01")]
    assert triples(parse_text("box 0.0.0.0 aa:bb:cc:dd:ee:01")) == [("box", "", "aa:bb:cc:dd:ee:01")]


def test_csv_with_header_reads_columns():
    csv_text = ("\ufeffHost Name,MAC,IP,Lease\r\n"
                '"Navi\'s Phone",DA-11-22-33-44-55,192.168.254.101,3600\r\n'
                "Android,3C22FB000003,192.168.254.102,3600\r\n")
    assert triples(parse_csv(csv_text)) == [
        ("Navi's Phone", "192.168.254.101", "da:11:22:33:44:55"),
        ("Android", "192.168.254.102", "3c:22:fb:00:00:03"),
    ]


def test_csv_without_header_falls_back_to_liberal_parse():
    assert triples(parse_csv("Phone;192.168.254.7;da:11:22:33:44:55\nTV;192.168.254.8;00:11:22:33:44:56\n")) == [
        ("Phone", "192.168.254.7", "da:11:22:33:44:55"), ("TV", "192.168.254.8", "00:11:22:33:44:56")]
    assert parse_csv("") == []


def test_file_encodings(tmp_path):
    path = tmp_path / "clients.csv"
    path.write_bytes("Name,IP,MAC\nCafé-TV,192.168.254.9,00:11:22:33:44:56\n".encode("cp1252"))
    assert triples(importer.parse_file(path)) == [("Café-TV", "192.168.254.9", "00:11:22:33:44:56")]
    path.write_bytes("Name,IP,MAC\nTV,192.168.254.9,00:11:22:33:44:56\n".encode("utf-16"))
    assert triples(importer.parse_file(path)) == [("TV", "192.168.254.9", "00:11:22:33:44:56")]


# ---------------------------------------------------------------- preview / apply

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def device(mac, ip, name="", auto="", source="", online=True):
    return Device(mac=mac, last_ip=ip, vendor="", private_mac=False, name=name, owner="", type="", known=False,
                  notes="", first_seen=NOW, last_seen=NOW, online=online, missed_scans=0, notified_at=None,
                  acknowledged=False, auto_name=auto, auto_source=source)


def test_preview_statuses():
    devices = [
        device("aa:aa:aa:00:00:01", "192.168.254.101"),
        device("aa:aa:aa:00:00:02", "192.168.254.102", auto="old-name", source=names.MDNS),
        device("aa:aa:aa:00:00:03", "192.168.254.103", auto="TV", source=names.IMPORT),
        device("aa:aa:aa:00:00:04", "192.168.254.104", auto="This PC (X)", source=names.THIS_PC),
        device("aa:aa:aa:00:00:05", "192.168.254.105", name="Mine"),
        device("aa:aa:aa:00:00:06", "192.168.254.106", online=False),
        device("aa:aa:aa:00:00:07", "192.168.254.106", online=True),
    ]
    entries = [
        ImportEntry("phone", "", "aa:aa:aa:00:00:01", 1),
        ImportEntry("new-name", "192.168.254.102", "aa:aa:aa:00:00:02", 2),
        ImportEntry("TV", "", "aa:aa:aa:00:00:03", 3),
        ImportEntry("other", "", "aa:aa:aa:00:00:04", 4),
        ImportEntry("router-name", "192.168.254.105", "", 5),
        ImportEntry("ghost", "", "aa:aa:aa:00:00:99", 6),
        ImportEntry("by-ip", "192.168.254.106", "", 7),
        ImportEntry("stale-ip-entry", "192.168.254.101", "aa:aa:aa:00:00:77", 8),  # MAC contradicts the IP
    ]
    rows = {r.entry.hostname: r for r in importer.preview(entries, devices)}
    assert rows["phone"].status == NEW
    assert rows["new-name"].status == CHANGED and "old-name" in rows["new-name"].note
    assert rows["TV"].status == SKIP and "Already" in rows["TV"].note
    assert rows["other"].status == SKIP and "This PC" in rows["other"].note
    assert rows["router-name"].status == NEW and "Mine" in rows["router-name"].note
    assert rows["ghost"].status == SKIP and rows["ghost"].device is None
    assert rows["by-ip"].device.mac == "aa:aa:aa:00:00:07"  # online device wins an IP clash
    assert rows["stale-ip-entry"].status == SKIP
    ordered = [r.status for r in importer.preview(entries, devices)]
    assert ordered == sorted(ordered, key={NEW: 0, CHANGED: 1, SKIP: 2}.get)


def test_preview_uses_aliases_and_last_line_wins():
    devices = [device("aa:aa:aa:00:00:01", "192.168.254.101")]
    entries = [ImportEntry("first", "", "da:00:00:00:00:09", 1), ImportEntry("second", "", "da:00:00:00:00:09", 2)]
    rows = importer.preview(entries, devices, aliases={"da:00:00:00:00:09": "aa:aa:aa:00:00:01"})
    assert [(r.entry.hostname, r.status) for r in rows] == [("second", NEW)]


def test_apply_writes_auto_names_with_import_source_and_respects_this_pc():
    with Store() as store:
        from tests.test_storage import FakeLookup, PHONE, ROUTER, result

        store.apply_scan(result(("192.168.1.1", ROUTER), ("192.168.1.20", PHONE)), lookup=FakeLookup())
        store.set_auto_name(ROUTER, "This PC (X)", names.THIS_PC)
        store.set_auto_name(PHONE, "mdns-name", names.MDNS)
        entries = [ImportEntry("Navis-iPhone", "192.168.1.20", PHONE, 1), ImportEntry("rtr", "", ROUTER, 2)]
        rows = importer.preview(entries, store.devices())
        assert importer.apply(store, rows) == 1
        d = store.device(PHONE)
        assert (d.auto_name, d.auto_source) == ("Navis-iPhone", names.IMPORT)
        assert store.device(ROUTER).auto_name == "This PC (X)"
