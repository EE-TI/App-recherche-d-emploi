; Installateur Windows (Inno Setup 6). Construit par GitHub Actions.
; Installation pour l'utilisateur courant : aucun droit d'administrateur requis.
#ifndef AppVersion
  #define AppVersion "4.0.0"
#endif

[Setup]
AppId={{6E3B1F0A-5C2D-4B8E-9A47-2F1D8C3E7B10}
AppName=Recherche d'emploi
AppVersion={#AppVersion}
AppPublisher=Chambre de commerce
DefaultDirName={localappdata}\Programs\RechercheEmploi
DefaultGroupName=Recherche d'emploi
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=RechercheEmploi-Installateur-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "..\dist\RechercheEmploi\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Recherche d'emploi"; Filename: "{app}\RechercheEmploi.exe"
Name: "{autodesktop}\Recherche d'emploi"; Filename: "{app}\RechercheEmploi.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RechercheEmploi.exe"; Description: "Ouvrir Recherche d'emploi"; Flags: nowait postinstall skipifsilent
