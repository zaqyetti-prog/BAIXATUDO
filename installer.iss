[Setup]
; mesmo AppId de antes, para atualizar por cima da instalacao antiga
AppId=BaixaTudo
AppName=ZCREATOOLS
AppVersion=1.0
DefaultDirName={autopf}\ZCreatools
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputBaseFilename=ZCreatools-Setup
SetupIconFile=icone.ico
UninstallDisplayIcon={app}\ZCreatools.exe
ArchitecturesInstallIn64BitMode=x64compatible

[InstallDelete]
Type: files; Name: "{app}\BaixaTudo.exe"
Type: files; Name: "{autoprograms}\BaixaTudo.lnk"
Type: files; Name: "{autodesktop}\BaixaTudo.lnk"

Type: files; Name: "{autoprograms}\ZCreatools.lnk"
Type: files; Name: "{autodesktop}\ZCreatools.lnk"

[Files]
Source: "dist\ZCreatools.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\ZCREATOOLS"; Filename: "{app}\ZCreatools.exe"
Name: "{autodesktop}\ZCREATOOLS"; Filename: "{app}\ZCreatools.exe"

[Run]
Filename: "{app}\ZCreatools.exe"; Description: "Abrir o ZCREATOOLS"; Flags: nowait postinstall
