; Instalador de Windows (Inno Setup). Se compila automáticamente en GitHub Actions.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "Cámaras Trampa"

[Setup]
AppId={{6F3C2B9E-4E1A-4B7D-9C55-3A1D2E7B8F01}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Proyecto Cámaras Trampa
DefaultDirName={localappdata}\Programs\CamarasTrampa
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=CamarasTrampa-{#MyAppVersion}-Windows-Instalador
SetupIconFile=recursos\icono.ico
UninstallDisplayIcon={app}\CamarasTrampa.exe
Compression=lzma2/ultra64
SolidCompression=yes
DiskSpanning=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "dist\CamarasTrampa\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\CamarasTrampa.exe"
Name: "{group}\Desinstalar"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\CamarasTrampa.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\CamarasTrampa.exe"; Description: "Abrir el programa"; Flags: nowait postinstall skipifsilent
