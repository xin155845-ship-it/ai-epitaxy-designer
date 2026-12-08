#define AppName "AI Epitaxy Designer"
#include "release.iss"
#ifndef PayloadDir
#define PayloadDir "..\work\frozen\AI Epitaxy Designer"
#endif

[Setup]
AppId={code:InstallationId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName=AI能带与外延结构设计平台 {#AppVersion}
AppPublisher=AI Epitaxy Designer
DefaultDirName={localappdata}\Programs\{code:InstallationGroup}
DefaultGroupName={code:InstallationGroup}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputDir=..\outputs
OutputBaseFilename={#InstallerBase}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LanguageDetectionMethod=none
ShowLanguageDialog=no
UsePreviousLanguage=no
UninstallDisplayIcon={app}\AI Epitaxy Designer.exe
CloseApplications=yes
RestartApplications=no
SignedUninstaller=no
VersionInfoVersion={#AppVersion}.0
SetupLogging=yes
SetupIconFile=..\assets\app_icon.ico

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "qt-licenses\*"; DestDir: "{app}\qt-licenses"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\outputs\v{#AppVersion}_安装说明.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\AI能带与外延结构设计平台"; Filename: "{app}\AI Epitaxy Designer.exe"; WorkingDir: "{app}"
Name: "{group}\卸载AI Epitaxy Designer"; Filename: "{uninstallexe}"
Name: "{autodesktop}\AI能带与外延结构设计平台"; Filename: "{app}\AI Epitaxy Designer.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\AI Epitaxy Designer.exe"; Description: "启动AI能带与外延结构设计平台"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\AI Epitaxy Designer.exe"; Parameters: "--stop"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "StopLocalWorkbench"

[Code]
function InstallationId(Param: String): String;
begin
  if ExpandConstant('{param:ISOLATEDQA|0}') = '1' then
    Result := '{0D1597BD-3219-4AA8-9373-BFC788BA77C0}'
  else
    Result := '{B7D11620-F216-46E4-8BE8-F538BCAD1205}';
end;

function InstallationGroup(Param: String): String;
begin
  if ExpandConstant('{param:ISOLATEDQA|0}') = '1' then
    Result := 'AI Epitaxy Designer QA'
  else
    Result := 'AI Epitaxy Designer';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  if FileExists(ExpandConstant('{app}\AI Epitaxy Designer.exe')) then
    Exec(ExpandConstant('{app}\AI Epitaxy Designer.exe'), '--stop', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
