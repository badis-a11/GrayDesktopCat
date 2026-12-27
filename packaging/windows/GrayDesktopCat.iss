; ===========================================================================
;  GrayDesktopCat - Inno Setup installer script
;
;  Builds GrayDesktopCat_Setup.exe from the PyInstaller one-folder output in
;  dist\GrayDesktopCat\.  Requires Inno Setup 6.6+ or Inno Setup 7 (for the
;  multi-DPI wizard images and x64compatible architecture identifiers).
;
;  Compile from the project root:
;      ISCC.exe /DAppVersion=1.0.0 packaging\windows\GrayDesktopCat.iss
;  or simply run:
;      scripts\build_installer.bat
;
;  Installed layout:
;      {autopf}\GrayDesktopCat\GrayDesktopCat.exe   (plus _internal\)
;      Start Menu shortcut + optional Desktop shortcut
;      Optional HKCU Run value "GrayDesktopCat" for launch at sign-in
;
;  The uninstaller removes the installed files, shortcuts, the autostart value
;  (whether set by the installer or by the app's Settings dialog) and the
;  per-user settings folder %APPDATA%\GrayDesktopCat.
; ===========================================================================

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

#define AppName "GrayDesktopCat"
#define AppExeName "GrayDesktopCat.exe"
#define ProjectRoot "..\.."
#define RunSubKey "Software\Microsoft\Windows\CurrentVersion\Run"
#define RunValueName "GrayDesktopCat"

[Setup]
; A stable AppId keeps upgrades attached to the same uninstall entry.
AppId={{72BCED2F-E045-44CA-BD3B-F79CBA501FB3}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=GrayDesktopCat
AppPublisherURL=https://github.com/badis-a11/GrayDesktopCat
AppSupportURL=https://github.com/badis-a11/GrayDesktopCat/issues
AppUpdatesURL=https://github.com/badis-a11/GrayDesktopCat/releases
AppCopyright=Copyright (C) 2026 GrayDesktopCat
VersionInfoVersion={#AppVersion}
VersionInfoCompany=GrayDesktopCat
VersionInfoDescription=GrayDesktopCat Setup
VersionInfoProductName=GrayDesktopCat
VersionInfoProductVersion={#AppVersion}

; Default to a per-user install ("Install for me only") in %LOCALAPPDATA%\Programs,
; while letting the user choose an all-users install in Program Files instead.
DefaultDirName={autopf}\GrayDesktopCat
DefaultGroupName={#AppName}
DisableDirPage=auto
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline

; Windows 10/11 on x64 (the PyInstaller payload is a 64-bit executable).
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

OutputDir={#ProjectRoot}\dist\installer
OutputBaseFilename=GrayDesktopCat_Setup
SetupIconFile={#ProjectRoot}\assets\icons\cat.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}

WizardStyle=modern
; Inno Setup 6.6+/7 picks the image that best matches the current DPI scale.
WizardImageFile={#ProjectRoot}\assets\installer\wizard-side-100.png,{#ProjectRoot}\assets\installer\wizard-side-150.png,{#ProjectRoot}\assets\installer\wizard-side-200.png
WizardSmallImageFile={#ProjectRoot}\assets\installer\wizard-small-100.png,{#ProjectRoot}\assets\installer\wizard-small-150.png,{#ProjectRoot}\assets\installer\wizard-small-200.png

Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Start {#AppName} automatically when I sign in to &Windows"; GroupDescription: "Startup:"

[Files]
Source: "{#ProjectRoot}\dist\GrayDesktopCat\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Comment: "GrayDesktopCat desktop pet"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"; Comment: "Uninstall {#AppName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Comment: "GrayDesktopCat desktop pet"; Tasks: desktopicon

[Registry]
; Written when the "autostart" task is selected; the name matches
; src/utils/startup.py (RUN_VALUE_NAME), which toggles the same value in-app.
Root: HKCU; Subkey: "{#RunSubKey}"; ValueType: string; ValueName: "{#RunValueName}"; ValueData: """{app}\{#AppExeName}"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

; On upgrades, remove the previous PyInstaller payload before copying the new
; one so stale DLLs/plugins from an older build can never linger.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#AppExeName}"

; Clean uninstall: remove runtime leftovers and the user's settings folder.
; (The _internal directory and exe are normally removed automatically as
; installed files; listing them here guarantees nothing is left behind.)
[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#AppExeName}"
Type: filesandordirs; Name: "{userappdata}\GrayDesktopCat"

[Code]
var
  AppStopped: Boolean;

procedure StopRunningApp();
var
  ResultCode: Integer;
begin
  { Called from both PrepareToInstall and ssInstall: only run the helper once. }
  if AppStopped then
    Exit;
  AppStopped := True;
  if FileExists(ExpandConstant('{app}\{#AppExeName}')) then
  begin
    { GrayDesktopCat.exe --quit asks a running pet to save its position and exit.
      Used during upgrades (PrepareToInstall runs before Setup checks for files
      in use) and during uninstall, so no locked files are left behind. }
    if not Exec(
      ExpandConstant('{app}\{#AppExeName}'), '--quit', ExpandConstant('{app}'),
      SW_HIDE, ewWaitUntilTerminated, ResultCode
    ) then
      Log('GrayDesktopCat: could not run the --quit helper.');
    Sleep(800);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningApp();
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    StopRunningApp();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    StopRunningApp();
    { Remove the startup entry even if it was enabled from the Settings dialog. }
    RegDeleteValue(HKCU, '{#RunSubKey}', '{#RunValueName}');
  end;
end;
