#ifndef MyAppVersion
  #define MyAppVersion "2.7.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist_portable\Driftweb Optimizer"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{7B6F3E1A-4D8C-4A9E-9F2B-6C1E8D5A3B74}
AppName=Driftweb Optimizer
AppVersion={#MyAppVersion}
AppPublisher=Driftweb
AppPublisherURL=https://github.com/endrigocostaluiz/Driftweb-Optimizer
AppSupportURL=https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases
AppUpdatesURL=https://github.com/endrigocostaluiz/Driftweb-Optimizer/releases
DefaultDirName={autopf}\Driftweb Optimizer
DefaultGroupName=Driftweb Optimizer
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
OutputDir={#OutputDir}
OutputBaseFilename=Driftweb-Optimizer-Setup
SetupIconFile=..\assets\driftweb-optimizer.ico
UninstallDisplayIcon={app}\Driftweb Optimizer.exe
UninstallDisplayName=Driftweb Optimizer
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=*.exe
RestartApplications=no
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany=Driftweb
VersionInfoDescription=Instalador do Driftweb Optimizer para Windows
VersionInfoProductName=Driftweb Optimizer
VersionInfoProductVersion={#MyAppVersion}.0

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Driftweb Optimizer"; Filename: "{app}\Driftweb Optimizer.exe"
Name: "{autodesktop}\Driftweb Optimizer"; Filename: "{app}\Driftweb Optimizer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Driftweb Optimizer.exe"; Description: "{cm:LaunchProgram,Driftweb Optimizer}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Driftweb Optimizer.exe"; Parameters: "--skip-update"; Flags: nowait skipifnotsilent
