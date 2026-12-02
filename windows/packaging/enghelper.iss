; Inno Setup 6 script for the Windows build.
;
;   powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1 -Installer
;
; Produces dist\EngHelper-Setup-<version>.exe from dist\windows\EngHelper\.
; Keep MyAppVersion in sync with desktop\enghelper\__init__.py (1.0.10 today).
; Per-user install: no admin prompt, data stays in %APPDATA%\EngHelper.

#define MyAppName "EngHelper"
#define MyAppVersion "1.0.10"
#define MyAppPublisher "Shark"
#define MyAppExeName "EngHelper.exe"
#define BuildDir "..\..\dist\windows\EngHelper"

[Setup]
AppId={{7C4E1D2A-5B8F-4C31-9D6E-2A0B7F5C8E41}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=EngHelper-Setup-{#MyAppVersion}
SetupIconFile=enghelper.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
#if FileExists(AddBackslash(SourcePath) + "Languages\ChineseSimplified.isl")
Name: "chinesesimplified"; MessagesFile: "Languages\ChineseSimplified.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
