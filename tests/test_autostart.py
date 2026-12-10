from nookwatch.core import autostart


class FakeRunKey:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


def test_command_prefers_pythonw(tmp_path):
    python = tmp_path / "python.exe"
    python.touch()
    assert autostart.command_line(str(python)) == f'"{python}" -m nookwatch.ui.app --minimized'
    (tmp_path / "pythonw.exe").touch()
    assert autostart.command_line(str(python)) == f'"{tmp_path / "pythonw.exe"}" -m nookwatch.ui.app --minimized'


def test_enable_and_undo_leaves_other_entries_alone(tmp_path):
    key = FakeRunKey({"OneDrive": "onedrive.exe /background"})
    exe = str(tmp_path / "python.exe")
    assert not autostart.is_enabled(key)

    autostart.set_enabled(True, key, exe)
    assert autostart.is_enabled(key) and autostart.is_current(key, exe)
    assert "--minimized" in key.values["Nookwatch"]

    autostart.set_enabled(False, key, exe)
    assert key.values == {"OneDrive": "onedrive.exe /background"}
    autostart.set_enabled(False, key, exe)  # idempotent
    assert not autostart.is_enabled(key)


def test_is_current_detects_stale_path(tmp_path):
    key = FakeRunKey({"Nookwatch": '"C:\\old\\pythonw.exe" -m nookwatch.ui.app --minimized'})
    assert autostart.is_enabled(key)
    assert not autostart.is_current(key, str(tmp_path / "python.exe"))
