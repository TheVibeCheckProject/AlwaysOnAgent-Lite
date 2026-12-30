; The installer people download: built by scripts/build_executable.py, which passes the defines below.
; Per-user install (no admin prompt), into %LOCALAPPDATA%\Programs. Settings and memory live in ~/.alwayson_lite and
; are kept on uninstall, so reinstalling or updating never loses anything.

#ifndef MyAppVersion
  #define MyAppVersion "1.3.0"
#endif
#ifndef MyAppNumbers
  #define MyAppNumbers "1.3.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\AlwaysOnAgent-Lite"
#endif
#ifndef IconFile
  #define IconFile "..\build\stage\lite.ico"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

#define MyAppName "AlwaysOnAgent Lite"
#define MyAppExe "AlwaysOnAgent-Lite.exe"

[Setup]
AppId={{8C7E3A52-5D1B-4C7B-9C2E-6F1A2B3C4D5E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=The Vibe Check Project
AppPublisherURL=https://thevibecheckproject.com
VersionInfoVersion={#MyAppNumbers}
VersionInfoProductVersion={#MyAppNumbers}
VersionInfoProductName={#MyAppName}
VersionInfoCompany=The Vibe Check Project
VersionInfoDescription={#MyAppName} installer
VersionInfoCopyright=The Vibe Check Project. MIT License.
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=AlwaysOnAgent-Lite-Setup-{#MyAppVersion}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on my desktop"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start {#MyAppName} when I turn on my computer (it waits quietly in the tray)"; GroupDescription: "Starting up:"

; The last version's own files go first: one left behind stopped 1.3.0 from opening when it was installed over 1.2.0 (websockets,
; 2026-12-30). Nothing of the person's is in there: their settings and notes are in .alwayson_lite, in their home folder
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AlwaysOnAgentLite"; ValueData: """{app}\{#MyAppExe}"" --tray"; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Open {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#MyAppExe} /F"; Flags: runhidden; RunOnceId: "StopLite"
