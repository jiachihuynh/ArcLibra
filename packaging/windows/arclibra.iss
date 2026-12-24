; Inno Setup: per-user installer, no administrator rights
#define Name "ArcLibra"
[Setup]
AppId={{6C0B8E2E-7F0A-4F0C-9C39-A2C11B2A0001}
AppName={#Name}
AppVersion={#Version}
AppPublisher=ArcLibra
AppPublisherURL=https://github.com/jiachihuynh/ArcLibra
DefaultDirName={localappdata}\Programs\ArcLibra
DefaultGroupName={#Name}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=arclibra.ico
UninstallDisplayIcon={app}\ArcLibra.exe
OutputDir=..\..\dist
OutputBaseFilename=ArcLibra-{#Version}-windows-x64-setup
ChangesAssociations=yes
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut / Tạo biểu tượng trên màn hình"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\ArcLibra\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\..\build\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{autoprograms}\ArcLibra"; Filename: "{app}\ArcLibra.exe"
Name: "{autodesktop}\ArcLibra"; Filename: "{app}\ArcLibra.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Classes\ArcLibra.Book"; ValueType: string; ValueData: "Ebook"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\ArcLibra.Book\DefaultIcon"; ValueType: string; ValueData: "{app}\ArcLibra.exe,0"
Root: HKCU; Subkey: "Software\Classes\ArcLibra.Book\shell\open\command"; ValueType: string; ValueData: """{app}\ArcLibra.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\.epub\OpenWithProgids"; ValueType: string; ValueName: "ArcLibra.Book"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.azw3\OpenWithProgids"; ValueType: string; ValueName: "ArcLibra.Book"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.azw\OpenWithProgids"; ValueType: string; ValueName: "ArcLibra.Book"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.mobi\OpenWithProgids"; ValueType: string; ValueName: "ArcLibra.Book"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.prc\OpenWithProgids"; ValueType: string; ValueName: "ArcLibra.Book"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "ArcLibra.Book"; Flags: uninsdeletevalue

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2..."; Check: NeedsWebView2
Filename: "{app}\ArcLibra.exe"; Description: "ArcLibra"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsWebView2: Boolean;
var v: String;
begin
  Result := not (
    (RegQueryStringValue(HKLM32, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) and (v <> '') and (v <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) and (v <> '') and (v <> '0.0.0.0')));
end;
