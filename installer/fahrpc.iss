; FAHRPC-Recode Windows Installer — Inno Setup 6
; Build: ISCC installer\fahrpc.iss  (from the project root)
;   or with version override: ISCC /DAppVersion=0.2.0 installer\fahrpc.iss

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

#define AppName      "FAHRPC-Recode"
#define AppPublisher "Bandokii"
#define AppURL       "https://github.com/Bandokii/FahRpc-Recode"
#define AppExeName   "fahrpc.exe"

[Setup]
AppId={{4F2A7B3C-E156-4D89-9A23-B5C8D0F1E2A3}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=FAHRPC-Recode-Setup-{#AppVersion}
SetupIconFile=..\fahrpc-recode.ico
WizardImageFile=assets\wizard-image.bmp
WizardSmallImageFile=assets\wizard-small-image.bmp
Compression=lzma
SolidCompression=yes
WizardStyle=modern
; Install to user's local appdata — no admin / UAC prompt required.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Start FAHRPC-Recode automatically when I log in (runs in system tray)"; Flags: unchecked

[Files]
; The PyInstaller onedir bundle — fahrpc.exe plus _internal/.
Source: "..\dist\fahrpc\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\FAHRPC-Recode"; Filename: "{app}\{#AppExeName}"; Parameters: "run"; Comment: "Start the FAHRPC-Recode Folding@Home Discord monitor"
Name: "{group}\Uninstall FAHRPC-Recode";  Filename: "{uninstallexe}"

[Registry]
; Optional autostart — writes to HKCU Run so no admin required.
; Uses --quiet so the console window does not flash on login; the tray icon
; provides Show Console / Hide Console / Exit controls.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
  ValueType: string; ValueName: "FAHRPC-Recode"; \
  ValueData: """{app}\{#AppExeName}"" --quiet run"; \
  Flags: uninsdeletevalue; Tasks: autostart

[UninstallRun]
; Kill any running instance before files are removed.
Filename: "taskkill"; Parameters: "/IM {#AppExeName} /F"; \
  Flags: runhidden; RunOnceId: "KillFAHRPC"
