; Inno Setup 6 script for Dynamic Island (per-user install).
; Build: .\packaging\build.ps1  (or ISCC.exe /DMyAppVersion=1.0.0 installer.iss)

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "Dynamic Island"
#define MyAppPublisher "Lore11-P"
#define MyAppExeName "DynamicIsland.exe"

[Setup]
AppId={{D7B8A3A8-3F1D-4C47-9C6B-5A2E8C9F1A10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\Dynamic Island
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=DynamicIsland-{#MyAppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
LicenseFile=..\LICENSE

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
italian.AdditionalIcons=Icone aggiuntive:
english.AdditionalIcons=Additional icons:
italian.AutostartTask=Avvia Dynamic Island all'accensione
english.AutostartTask=Launch Dynamic Island at startup
italian.LaunchProgram=Avvia Dynamic Island
english.LaunchProgram=Launch Dynamic Island

[Tasks]
; Optional: the app also manages autostart from its settings.
Name: "autostart"; Description: "{cm:AutostartTask}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\DynamicIsland\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{userstartup}\{#MyAppName}.lnk"
