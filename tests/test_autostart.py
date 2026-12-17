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


def test_compiled_app_registers_its_own_exe(tmp_path):
    exe = tmp_path / "Nookwatch.exe"
    assert autostart.command_line(str(exe), frozen=True) == f'"{exe}" --minimized'
    key = FakeRunKey()
    autostart.set_enabled(True, key, str(exe), frozen=True)
    assert key.values["Nookwatch"] == f'"{exe}" --minimized'
    assert autostart.is_current(key, str(exe), frozen=True)


def test_refresh_repoints_a_stale_entry_when_compiled(tmp_path):
    new = tmp_path / "new" / "Nookwatch.exe"
    key = FakeRunKey({"Nookwatch": '"C:\\old\\Nookwatch.exe" --minimized'})
    assert autostart.refresh(key, str(new), frozen=True)
    assert key.values["Nookwatch"] == f'"{new}" --minimized'
    assert not autostart.refresh(key, str(new), frozen=True)  # already current


def test_refresh_never_turns_autostart_on_or_runs_from_source(tmp_path):
    exe = str(tmp_path / "Nookwatch.exe")
    off = FakeRunKey()
    assert not autostart.refresh(off, exe, frozen=True)
    assert off.values == {}
    stale = FakeRunKey({"Nookwatch": '"C:\\old\\Nookwatch.exe" --minimized'})
    assert not autostart.refresh(stale, exe, frozen=False)  # source runs leave an installed entry alone
    assert stale.values["Nookwatch"].startswith('"C:\\old')


def test_compiled_command_uses_the_module_path_not_sys_executable(monkeypatch):
    monkeypatch.setattr(autostart, "current_exe", lambda: r"C:\Apps\Nookwatch\Nookwatch.exe")
    monkeypatch.setattr(autostart.sys, "executable", r"C:\Apps\Nookwatch\python.exe")  # Nuitka's fake one
    assert autostart.command_line(frozen=True) == r'"C:\Apps\Nookwatch\Nookwatch.exe" --minimized'


def test_current_exe_is_an_existing_absolute_path_from_source():
    from pathlib import Path

    exe = Path(autostart.current_exe())
    assert exe.is_absolute() and exe.exists()
