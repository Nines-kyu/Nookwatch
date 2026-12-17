from nookwatch.core import appid


def test_id_is_the_documented_one():
    assert appid.APP_USER_MODEL_ID == "NaviRosca.Nookwatch"


def test_set_id_reports_success_without_a_window(monkeypatch):
    calls = []

    class Shell32:
        class SetCurrentProcessExplicitAppUserModelID:
            def __new__(cls, value):
                calls.append(value.value)
                return 0

    class Windll:
        shell32 = Shell32

    monkeypatch.setattr(appid.ctypes, "windll", Windll, raising=False)
    assert appid.set_current_process_id()
    assert calls == ["NaviRosca.Nookwatch"]


def test_register_display_name_writes_name_and_icon():
    written = {}

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeWinreg:
        HKEY_CURRENT_USER = "HKCU"
        KEY_SET_VALUE = 2
        REG_SZ = 1

        @staticmethod
        def CreateKeyEx(root, path, reserved, access):
            written["path"] = (root, path)
            return Key()

        @staticmethod
        def SetValueEx(key, name, reserved, kind, value):
            written[name] = value

    assert appid.register_display_name("C:\\app\\nookwatch.ico", FakeWinreg)
    assert written["path"] == ("HKCU", r"Software\Classes\AppUserModelId\NaviRosca.Nookwatch")
    assert written["DisplayName"] == "Nookwatch"
    assert written["IconUri"] == "C:\\app\\nookwatch.ico"
