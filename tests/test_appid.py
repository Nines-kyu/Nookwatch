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
