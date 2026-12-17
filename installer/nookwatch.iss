; Inno Setup script for Nookwatch. Build with scripts\build-installer.ps1
; (it passes /DAppVersion=<version from pyproject.toml>).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Nookwatch"
#define AppExe "Nookwatch.exe"
#define AppUserModelID "NaviRosca.Nookwatch"

[Setup]
; Never change this GUID: it is how an upgrade finds the existing install.
AppId={{6F0B7C1E-3D52-4B7A-9A6E-2C1D5E8F4A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Navi Rosca
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Per-user install, no admin prompt.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Nookwatch-Setup-{#AppVersion}
SetupIconFile=..\packaging\nookwatch.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "&Start Nookwatch with Windows (in the tray)"; Flags: unchecked

[Files]
Source: "..\dist\Nookwatch\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; An upgrade replaces the program files wholesale, so nothing stale from an older build is left behind.
; (Not {app}\* : that would also take the uninstaller.)
Type: filesandordirs; Name: "{app}\PySide6"
Type: filesandordirs; Name: "{app}\shiboken6"
Type: filesandordirs; Name: "{app}\nookwatch"
Type: filesandordirs; Name: "{app}\zeroconf"
Type: files; Name: "{app}\*.dll"
Type: files; Name: "{app}\*.pyd"

[Icons]
; The same AppUserModelID the app sets at start-up, so toasts and the taskbar say "Nookwatch".
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelID}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelID}"; Tasks: desktopicon

[Registry]
; Identical to what the app writes itself (nookwatch.core.autostart), so the two never disagree.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; \
  ValueData: """{app}\{#AppExe}"" --minimized"; Tasks: startup

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

procedure StopNookwatch;
var
  ResultCode: Integer;
begin
  { The app lives in the tray with no visible window, so ask Windows to end it; the database is
    SQLite in WAL mode and survives that. Output is hidden and failures (not running) are fine. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM {#AppExe}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM nookwatch-cli.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(500);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopNookwatch;
  Result := '';
end;

function InitializeUninstall: Boolean;
begin
  StopNookwatch;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Value, DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    { Remove start-with-Windows even when it was switched on later from Settings, but only if it
      points into this installation. }
    if RegQueryStringValue(HKCU, RunKey, '{#AppName}', Value) then
      if Pos(Lowercase(ExpandConstant('{app}')), Lowercase(Value)) > 0 then
        RegDeleteValue(HKCU, RunKey, '{#AppName}');
    { the toast display name the app registers for its AppUserModelID }
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\AppUserModelId\{#AppUserModelID}');
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{userappdata}\{#AppName}');
    if DirExists(DataDir) and not UninstallSilent then
      if MsgBox('Also delete your device list, history and settings?' + #13#10 + #13#10 + DataDir + #13#10 + #13#10 +
                'Choose No to keep them for a later reinstall.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
