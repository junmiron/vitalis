; Inno Setup 6 script for Vitalis Desktop (Windows 11 x64 Program Files installer).
; Build via: ISCC.exe /DAppVersion=2.1.0 packaging\windows\vitalis.iss

#ifndef AppVersion
  #define AppVersion "2.1.0"
#endif

[Setup]
AppId={{8F6C2B54-3F4E-4B18-9F8D-7A93D2A5C411}
AppName=Vitalis
AppVersion={#AppVersion}
AppVerName=Vitalis {#AppVersion}
AppPublisher=Vitalis Project
DefaultDirName={autopf}\Vitalis
DefaultGroupName=Vitalis
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir=..\..\dist\installer
OutputBaseFilename=Vitalis-Setup-{#AppVersion}-win64
SetupIconFile=vitalis.ico
UninstallDisplayIcon={app}\Vitalis.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\Vitalis\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Vitalis\Vitalis"; Filename: "{app}\Vitalis.exe"; IconFilename: "{app}\Vitalis.exe"
Name: "{autodesktop}\Vitalis"; Filename: "{app}\Vitalis.exe"; IconFilename: "{app}\Vitalis.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Vitalis.exe"; Description: "{cm:LaunchProgram,Vitalis}"; Flags: nowait postinstall skipifsilent
