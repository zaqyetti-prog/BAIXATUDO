[Setup]
AppName=BaixaTudo
AppVersion=1.0
DefaultDirName={autopf}\BaixaTudo
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputBaseFilename=BaixaTudo-Setup
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "dist\BaixaTudo.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\BaixaTudo"; Filename: "{app}\BaixaTudo.exe"
Name: "{autodesktop}\BaixaTudo"; Filename: "{app}\BaixaTudo.exe"

[Run]
Filename: "{app}\BaixaTudo.exe"; Description: "Abrir o BaixaTudo"; Flags: nowait postinstall
