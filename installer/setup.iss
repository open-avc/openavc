; OpenAVC Installer Script for Inno Setup 6
;
; Builds: OpenAVC-Setup-{version}.exe
;
; Install Inno Setup 6 from https://jrsoftware.org/isdl.php (BSD license)
; Build:  "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\setup.iss
;
; Before running this script, build the PyInstaller bundles:
;   pyinstaller installer/openavc.spec --noconfirm
;   pyinstaller installer/tray.spec --noconfirm

#define MyAppName "OpenAVC"
; MyAppVersion is normally injected by build.bat (or CI) via ISCC /DMyAppVersion=...
; The fallback below only takes effect if neither path supplies it, in which
; case the resulting installer's filename intentionally screams that the
; version didn't propagate.
#ifndef MyAppVersion
#define MyAppVersion "0.0.0-dev"
#endif
#define MyAppPublisher "OpenAVC"
#define MyAppURL "https://openavc.com"
#define MyAppExeName "openavc-server.exe"
#define MyTrayExeName "openavc-tray.exe"

[Setup]
AppId={{B8F3D2A1-7C4E-4F1A-9D8B-2E5A6C3F0D1E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=OpenAVC-Setup-{#MyAppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\openavc.ico
SetupIconFile=openavc.ico
; Don't restart the app automatically after uninstall/upgrade
CloseApplications=no
#ifdef SignedSetupDir
; The setup program that runs from the temp folder, and later becomes the
; uninstaller, is a separate file from the installer a user downloads, so
; signing the finished installer leaves it unsigned. A release build passes
; /DSignedSetupDir=<folder>: the first compile writes that program there and
; stops, the build signs it, and the second compile ships the signed copy.
; A local build passes nothing and is unsigned throughout.
SignedUninstaller=yes
SignedUninstallerDir={#SignedSetupDir}
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Components]
Name: "server"; Description: "OpenAVC Server"; Types: full compact; Flags: fixed
Name: "tray"; Description: "System Tray Application"; Types: full
Name: "shortcuts"; Description: "Desktop and Start Menu shortcuts"; Types: full
; The Windows service is mandatory (it runs the server at boot, and the tray's
; Start/Stop/Restart controls drive it). It is not an optional component on
; purpose: an install without the service leaves the tray unable to start
; anything. Its files and setup/removal steps below are therefore ungated.

[InstallDelete]
; What the release before left in _internal is cleared by ClearBundle (below),
; which keeps the folders a person's own files may be in.
; The Programmer and Panel shortcuts were fixed http://localhost:8080 links
; (.url files) before they went through the tray (.lnk). Remove the old ones so
; an upgrade does not leave both. Recreated below when the tray is not installed.
Type: files; Name: "{autodesktop}\OpenAVC Programmer.url"
Type: files; Name: "{group}\OpenAVC Programmer.url"
Type: files; Name: "{group}\OpenAVC Panel.url"

[Files]
; Server bundle - always installed unconditionally (server is a fixed/required
; component, and Inno Setup silently skips Components:-gated entries on upgrades
; when the registry Inno_SelectedComponents value is empty).
Source: "..\dist\openavc\openavc-server.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\openavc\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs
; Tray app bundle (merge into same directory to share DLLs). Its _internal part
; is ungated like the server's: every install clears _internal (ClearBundle,
; below), and a Components:-gated line skipped on an upgrade whose registry
; Inno_SelectedComponents value is empty would leave the tray without its
; libraries.
Source: "..\dist\openavc-tray\openavc-tray.exe"; DestDir: "{app}"; Flags: ignoreversion; Components: tray
Source: "..\dist\openavc-tray\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs skipifsourcedoesntexist
; NSSM + service scripts - always installed (the service is mandatory, and like
; the server bundle above, Components:-gating these would let Inno silently skip
; them on silent upgrades when the registry Inno_SelectedComponents value is empty).
Source: "nssm.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "install-service.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "start-service.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "secure-data-dir.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall-service.bat"; DestDir: "{app}"; Flags: ignoreversion
; Icon
Source: "openavc.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; The Programmer and Panel shortcuts go through the tray when it is installed
; (`--open`), so they follow a port changed in Settings > Network. Without the
; tray they are plain links to the default port.
; Desktop shortcut
Name: "{autodesktop}\OpenAVC Programmer"; Filename: "{app}\openavc-tray.exe"; Parameters: "--open programmer"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and tray
Name: "{autodesktop}\OpenAVC Programmer"; Filename: "http://localhost:8080/programmer"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and not tray
; Start Menu
Name: "{group}\OpenAVC Programmer"; Filename: "{app}\openavc-tray.exe"; Parameters: "--open programmer"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and tray
Name: "{group}\OpenAVC Programmer"; Filename: "http://localhost:8080/programmer"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and not tray
Name: "{group}\OpenAVC Panel"; Filename: "{app}\openavc-tray.exe"; Parameters: "--open panel"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and tray
Name: "{group}\OpenAVC Panel"; Filename: "http://localhost:8080/panel"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and not tray
; Brings the tray icon back after it was quit (otherwise it returns only at the next sign-in)
Name: "{group}\OpenAVC Tray"; Filename: "{app}\openavc-tray.exe"; IconFilename: "{app}\openavc.ico"; Components: shortcuts and tray
Name: "{group}\Uninstall OpenAVC"; Filename: "{uninstallexe}"; Components: shortcuts
; Tray app in Startup folder (use common startup so it works for all users)
Name: "{commonstartup}\OpenAVC Tray"; Filename: "{app}\openavc-tray.exe"; Components: tray

[Run]
; The service is installed and started by SetUpService below, which reads
; what each step answered.
; Launch tray app (a silent install that stopped it starts it again: StartTray below)
Filename: "{app}\openavc-tray.exe"; Flags: nowait postinstall skipifsilent; Components: tray; Description: "Launch OpenAVC system tray"
; Open Programmer IDE in browser (greyed out when the service was not set up:
; CurPageChanged below, which finds it by its description). With the tray it
; goes through it, as the shortcuts do, so it opens where the server recorded
; it listens; without it, a plain link to the default port.
Filename: "{app}\openavc-tray.exe"; Parameters: "--open programmer"; Flags: nowait postinstall skipifsilent; Components: tray; Description: "Open Programmer IDE in browser"
Filename: "http://localhost:8080/programmer"; Flags: shellexec nowait postinstall skipifsilent; Components: not tray; Description: "Open Programmer IDE in browser"

[UninstallRun]
; Stop and remove service
Filename: "{app}\uninstall-service.bat"; Parameters: """{app}"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"
; Kill tray app
Filename: "taskkill.exe"; Parameters: "/F /IM openavc-tray.exe"; Flags: runhidden; RunOnceId: "KillTray"; Components: tray

[Code]
// What PrepareToInstall (below) stopped: the service and a running tray
// (StartTray below). StartAgainWhatWasStopped starts each again when the
// install does not go ahead; InstallFinished says it got as far as its
// post-install step, which sets up and starts the service itself.
var
  ServiceStopped: Boolean;
  TrayWasRunning: Boolean;
  InstallFinished: Boolean;

// The tray after a silent install.
//
// An update runs this installer silently, from a scheduled task, as SYSTEM.
// PrepareToInstall stops the tray so its files can be replaced; the [Run]
// entry that starts it again is skipped when silent, and a program started
// as SYSTEM would not appear on anyone's desktop anyway. So a silent install
// that stopped a tray starts it again through a task for the Users group:
// run on demand, the task starts the tray in the session of each person
// signed in, and the tray's own mutex keeps it to one per session. The task
// is deleted straight away, which leaves the tray running. With nobody signed
// in it starts nothing, and the Startup entry brings the tray back at the
// next sign-in. A tray someone had quit stays quit.
const
  TrayTaskName = 'OpenAVC Tray';

// S as XML text in plain ASCII. schtasks reads a task file that has no XML
// declaration as UTF-8 and refuses one that declares another encoding, while
// SaveStringToFile writes the system code page, so anything outside ASCII in
// the install folder's name goes in as a character reference.
function XmlText(const S: String): String;
var
  I, Code: Integer;
begin
  Result := '';
  I := 1;
  while I <= Length(S) do
  begin
    Code := Ord(S[I]);
    // A character beyond U+FFFF is two UTF-16 units and one XML reference.
    if (Code >= $D800) and (Code <= $DBFF) and (I < Length(S)) then
    begin
      I := I + 1;
      Code := $10000 + (Code - $D800) * $400 + (Ord(S[I]) - $DC00);
    end;
    if (Code > 126) or (Code = 34) or (Code = 38) or (Code = 60) or (Code = 62) then
      Result := Result + '&#' + IntToStr(Code) + ';'
    else
      Result := Result + S[I];
    I := I + 1;
  end;
end;

// The task names the Users group by its SID, since the group's name is
// translated. It runs the tray with the person's own rights, and is never
// held back or stopped on battery or for running long, as a task otherwise is.
function TrayTaskXml(const TrayPath: String): String;
begin
  Result :=
    '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">' + #13#10 +
    '  <RegistrationInfo>' + #13#10 +
    '    <Author>OpenAVC</Author>' + #13#10 +
    '  </RegistrationInfo>' + #13#10 +
    '  <Settings>' + #13#10 +
    '    <MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy>' + #13#10 +
    '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>' + #13#10 +
    '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>' + #13#10 +
    '    <AllowHardTerminate>false</AllowHardTerminate>' + #13#10 +
    '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>' + #13#10 +
    '    <Priority>5</Priority>' + #13#10 +
    '    <Enabled>true</Enabled>' + #13#10 +
    '  </Settings>' + #13#10 +
    '  <Principals>' + #13#10 +
    '    <Principal id="Users">' + #13#10 +
    '      <GroupId>S-1-5-32-545</GroupId>' + #13#10 +
    '      <RunLevel>LeastPrivilege</RunLevel>' + #13#10 +
    '    </Principal>' + #13#10 +
    '  </Principals>' + #13#10 +
    '  <Actions Context="Users">' + #13#10 +
    '    <Exec>' + #13#10 +
    '      <Command>' + XmlText(TrayPath) + '</Command>' + #13#10 +
    '      <WorkingDirectory>' + XmlText(ExtractFileDir(TrayPath)) + '</WorkingDirectory>' + #13#10 +
    '    </Exec>' + #13#10 +
    '  </Actions>' + #13#10 +
    '</Task>' + #13#10;
end;

procedure StartTray(const TrayPath: String);
var
  TaskFile, SchTasks: String;
  ResultCode: Integer;
begin
  if not FileExists(TrayPath) then
    Exit;
  TaskFile := ExpandConstant('{tmp}\tray-task.xml');
  if not SaveStringToFile(TaskFile, TrayTaskXml(TrayPath), False) then
    Exit;
  SchTasks := ExpandConstant('{sys}\schtasks.exe');
  // Nothing here can fail the install: it has already succeeded.
  if Exec(SchTasks, '/create /f /tn "' + TrayTaskName + '" /xml "' + TaskFile + '"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
  begin
    Exec(SchTasks, '/run /tn "' + TrayTaskName + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(SchTasks, '/delete /f /tn "' + TrayTaskName + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;

// The service and the tray as they were, when the install does not go ahead
// after PrepareToInstall stopped them. Each is started once.
procedure StartAgainWhatWasStopped();
var
  ResultCode: Integer;
begin
  if ServiceStopped then
  begin
    Log('Starting the OpenAVC service again');
    Exec(ExpandConstant('{app}\nssm.exe'), 'start OpenAVC', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
  ServiceStopped := False;
  if TrayWasRunning then
    StartTray(ExpandConstant('{app}\openavc-tray.exe'));
  TrayWasRunning := False;
end;

// Files another program holds.
//
// A program that is not OpenAVC's can hold a file in the install folder: a
// web browser started from OpenAVC can load a library from there and keep it
// loaded for as long as it runs. Setup cannot replace a held file, and an
// install run silently, as an update runs it, gives up at the first one with
// part of the install already replaced, which leaves a server that cannot
// start. So before anything is copied, each file that cannot be replaced
// where it is is moved aside under another name in its own folder (Windows
// lets a loaded library be renamed, though not replaced or deleted), and the
// new one goes where it was. The holder goes on with the old copy until it
// ends. A moved copy is deleted at the next restart of Windows, or by the
// next install once nothing holds it. A held file that cannot be moved stops
// the install before anything is replaced: what was moved is put back, and
// what PrepareToInstall stopped is started again.
const
  MovedAsideEnding = '.openavc-replaced';
  ReparsePoint = $400;
  // How long PrepareToInstall waits for a program it stopped to let go of
  // its own file, in quarter seconds.
  StoppedProgramWait = 40;

function IsMovedAside(const FileName: String): Boolean;
var
  Ending: Integer;
begin
  Ending := Length(FileName) - Length(MovedAsideEnding);
  Result := (Ending > 0) and
    (CompareText(Copy(FileName, Ending + 1, Length(MovedAsideEnding)), MovedAsideEnding) = 0);
end;

// True when Setup can replace the file where it is: it opens for writing
// with nothing else let in. A loaded library, a file another program has
// open and a read-only file all refuse.
function CanReplaceInPlace(const FileName: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  try
    Stream := TFileStream.Create(FileName, fmOpenReadWrite or fmShareExclusive);
    Stream.Free;
    Result := True;
  except
  end;
end;

procedure AddTo(var List: TArrayOfString; const Item: String);
begin
  SetArrayLength(List, GetArrayLength(List) + 1);
  List[GetArrayLength(List) - 1] := Item;
end;

// A folder of the install's own to look inside: not . or .., nor a link to
// somewhere else.
function IsSubfolder(const FindRec: TFindRec): Boolean;
begin
  Result := ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and
    (FindRec.Name <> '.') and (FindRec.Name <> '..') and
    ((FindRec.Attributes and ReparsePoint) = 0);
end;

// Deletes every copy under Folder an install moved aside, where nothing
// holds it any more. The install and the uninstall both run it.
procedure DeleteMovedAside(const Folder: String);
var
  FindRec: TFindRec;
  Path: String;
begin
  if not FindFirst(Folder + '\*', FindRec) then
    Exit;
  try
    repeat
      Path := Folder + '\' + FindRec.Name;
      if IsSubfolder(FindRec) then
        DeleteMovedAside(Path)
      else if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and IsMovedAside(FindRec.Name) then
        DeleteFile(Path);
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

// Adds to Held every file under Folder that cannot be replaced where it is.
// A copy moved aside earlier is not the install's: it is left to
// DeleteMovedAside.
procedure FindHeldFiles(const Folder: String; var Held: TArrayOfString);
var
  FindRec: TFindRec;
  Path: String;
begin
  if not FindFirst(Folder + '\*', FindRec) then
    Exit;
  try
    repeat
      Path := Folder + '\' + FindRec.Name;
      if IsSubfolder(FindRec) then
        FindHeldFiles(Path, Held)
      else if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and
        not IsMovedAside(FindRec.Name) and not CanReplaceInPlace(Path) then
      begin
        Log('Cannot be replaced where it is: ' + Path);
        AddTo(Held, Path);
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

// A name beside FileName that no file has, ending in MovedAsideEnding.
function AsideName(const FileName: String): String;
var
  N: Integer;
begin
  Result := FileName + MovedAsideEnding;
  N := 1;
  while FileExists(Result) do
  begin
    Result := FileName + '.' + IntToStr(N) + MovedAsideEnding;
    N := N + 1;
  end;
end;

// Moves each of Held aside and marks the moved copy for deletion at the next
// restart of Windows. Returns the first that could not be moved, after
// putting back every one moved before it, or '' when all were moved.
function MoveAside(const Held: TArrayOfString): String;
var
  Moved, Aside: TArrayOfString;
  I, J: Integer;
begin
  Result := '';
  for I := 0 to GetArrayLength(Held) - 1 do
  begin
    AddTo(Aside, AsideName(Held[I]));
    if not RenameFile(Held[I], Aside[I]) then
    begin
      Result := Held[I];
      Log('Could not move aside ' + Held[I]);
      for J := GetArrayLength(Moved) - 1 downto 0 do
        if not RenameFile(Aside[J], Moved[J]) then
          Log('Could not put back ' + Moved[J] + ' from ' + Aside[J]);
      Exit;
    end;
    AddTo(Moved, Held[I]);
  end;
  for I := 0 to GetArrayLength(Moved) - 1 do
  begin
    Log('Moved aside a file another program holds: ' + Moved[I] + ' to ' + Aside[I]);
    try
      RestartReplace(Aside[I], '');
    except
      Log('Could not mark ' + Aside[I] + ' for deletion at the next restart: ' + GetExceptionMessage);
    end;
  end;
end;

// Moves aside every file under Folder that cannot be replaced where it is.
// Returns the first one that could not be moved, with nothing left moved, or
// '' when there was none.
function MoveHeldFilesAside(const Folder: String): String;
var
  Held: TArrayOfString;
begin
  Result := '';
  if not DirExists(Folder) then
    Exit;
  DeleteMovedAside(Folder);
  FindHeldFiles(Folder, Held);
  Result := MoveAside(Held);
end;

// Waits a while for a program PrepareToInstall stopped to let go of its own
// file, so a program that is ending is not taken for one that holds it.
procedure WaitUntilReplaceable(const FileName: String);
var
  Tries: Integer;
begin
  Tries := 0;
  while FileExists(FileName) and not CanReplaceInPlace(FileName) and (Tries < StoppedProgramWait) do
  begin
    Sleep(250);
    Tries := Tries + 1;
  end;
end;

function HeldFileMessage(const FileName: String): String;
begin
  Result := 'OpenAVC was not installed, because another program is using one of its files:' + #13#10 +
    FileName + #13#10#13#10 +
    'Nothing was changed. Close the program that has this file open, then run this installer again.';
end;

// The reason the Updates page gives after "because it".
function HeldFileReason(const FileName: String): String;
begin
  Result := 'could not replace ' + FileName + ', which another program has open';
end;

// The bundle the release before left.
//
// Inno Setup copies this release over {app} and never deletes a file on its
// own, so a file the release before shipped and this one does not would stay
// in _internal, which is on the frozen server's import path (an update on
// Linux or a Mac unpacks a release into a fresh folder instead). So the
// install clears _internal first, once PrepareToInstall has stopped what
// holds it and moved aside what another program still has open. It keeps the
// folders the first releases kept a person's projects, drivers and plugins in
// (the legacy folders in openavc/system_config.py): the server's first start
// moves them into the data folder. A file that cannot be deleted stays, and
// this release is laid over it.
const
  BundleUserFolders = 'driver_repo,plugin_repo,projects,saved_projects,user_templates';

function IsBundleUserFolder(const Name: String): Boolean;
begin
  Result := Pos(',' + Lowercase(Name) + ',', ',' + BundleUserFolders + ',') > 0;
end;

procedure ClearBundle(const Bundle: String);
var
  FindRec: TFindRec;
  Path: String;
begin
  if not FindFirst(Bundle + '\*', FindRec) then
    Exit;
  try
    repeat
      Path := Bundle + '\' + FindRec.Name;
      if IsSubfolder(FindRec) then
      begin
        if IsBundleUserFolder(FindRec.Name) then
          Log('Kept in the bundle: ' + Path)
        else if not DelTree(Path, True, True, True) then
          Log('Could not delete all of ' + Path);
      end
      else if ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and not IsMovedAside(FindRec.Name) then
      begin
        if not DeleteFile(Path) then
          Log('Could not delete ' + Path);
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

// The firewall's own rule store: one string value per rule, shaped
// "v2.33|Action=Allow|Active=TRUE|Dir=In|App=...|Name=OpenAVC|". Its field
// names are the same in every language; netsh's listing is printed in the
// language Windows is installed in, so what is there is always read from here.
const
  FirewallRulesKey = 'SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules';
  PluginRuleMarker = '|Name=OpenAVC plugin ';
  NoInboundRule = 0;
  ProgramRule = 1;
  PortRule = 2;

// Add the firewall rule during install, keep it on update, remove it during
// uninstall.
//
// The rule is program-scoped with NO port list: inbound traffic is allowed
// only while openavc-server.exe itself is listening on a port. That way
// every port the server can be configured to use — HTTP (8080 or custom),
// HTTPS (8443 or custom), the optional port-80 Short URLs listener — works
// the moment the feature is enabled in Settings, with no firewall edits and
// nothing left open that the server isn't serving. A port a plugin's own
// helper program listens on is not covered: that is a different executable,
// so the server opens it as a rule of its own (RemovePluginFirewallRules).
//
// An update keeps the rule it finds and only points it at this program, so
// what an administrator set on it (the addresses it allows, its profiles,
// whether it is enabled) stays. The one exception is a rule under this name
// with a port list: installers before 0.23.0 made it TCP 8080 only, which
// would block HTTPS and every other port the server can use, so it is
// replaced. With no rule, one is added that allows every address.

// What the store holds under one inbound rule name.
function InboundRuleKind(const RuleName: String): Integer;
var
  ValueNames: TArrayOfString;
  RuleString: String;
  I: Integer;
begin
  Result := NoInboundRule;
  if not RegGetValueNames(HKLM, FirewallRulesKey, ValueNames) then
    Exit;
  for I := 0 to GetArrayLength(ValueNames) - 1 do
  begin
    if RegQueryStringValue(HKLM, FirewallRulesKey, ValueNames[I], RuleString) and
      (Pos('|Name=' + RuleName + '|', RuleString) > 0) and
      (Pos('|Dir=In|', RuleString) > 0) then
    begin
      if Pos('|LPort', RuleString) > 0 then
      begin
        Result := PortRule;
        Exit;
      end;
      Result := ProgramRule;
    end;
  end;
end;

procedure KeepOrAddProgramRule(const RuleName, ProgramPath: String);
var
  ResultCode: Integer;
  Kind: Integer;
begin
  Kind := InboundRuleKind(RuleName);
  if Kind = ProgramRule then
  begin
    // "set ... new" changes only the fields it names.
    Exec('netsh.exe',
      'advfirewall firewall set rule name="' + RuleName + '" dir=in new program="' + ProgramPath + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exit;
  end;
  if Kind = PortRule then
    Exec('netsh.exe',
      'advfirewall firewall delete rule name="' + RuleName + '" dir=in',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('netsh.exe',
    'advfirewall firewall add rule name="' + RuleName + '" dir=in action=allow program="' + ProgramPath + '"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure AddFirewallRule();
begin
  KeepOrAddProgramRule('OpenAVC', ExpandConstant('{app}\openavc-server.exe'));
end;

procedure RemoveFirewallRule();
var
  ResultCode: Integer;
begin
  Exec('netsh.exe',
    'advfirewall firewall delete rule name="OpenAVC"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// The server opens a port a plugin asks for as a rule of its own, named
// "OpenAVC plugin <PROTOCOL> <port>" (openavc/system/firewall.py). Those rules
// are scoped by port, not by program, so one left behind keeps that port open
// for any program on this computer. They are found in the rule store above.
// Deleting by name removes every rule that carries it, so a name found twice
// is harmless.

procedure RemovePluginFirewallRules();
var
  ValueNames: TArrayOfString;
  RuleString, RuleName: String;
  I, NameStart, NameEnd, ResultCode: Integer;
begin
  if not RegGetValueNames(HKLM, FirewallRulesKey, ValueNames) then
    Exit;
  for I := 0 to GetArrayLength(ValueNames) - 1 do
  begin
    if RegQueryStringValue(HKLM, FirewallRulesKey, ValueNames[I], RuleString) then
    begin
      NameStart := Pos(PluginRuleMarker, RuleString);
      if NameStart > 0 then
      begin
        RuleName := Copy(RuleString, NameStart + Length('|Name='), Length(RuleString));
        NameEnd := Pos('|', RuleName);
        if NameEnd > 0 then
          RuleName := Copy(RuleName, 1, NameEnd - 1);
        Exec('netsh.exe',
          'advfirewall firewall delete rule name="' + RuleName + '"',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      end;
    end;
  end;
end;

// The service's environment.
//
// install-service.bat removes and re-creates the service at every install and
// update, with the installer's environment. Four of its variables are the
// installer's, always: the data, log and project paths and
// OPENAVC_SERVICE_MANAGED (NSSM restarts the server, so it must not start a
// replacement itself). Every other variable on the service is the
// administrator's, and an update keeps it: a proxy, a TLS setting,
// OPENAVC_BIND set to the AV adapter's address. OPENAVC_ALLOW_ANONYMOUS gets
// the installer's value (false) only when the service has none. An installed
// server asks for the admin password with it unset as well, so keeping an
// administrator's value opens nothing they did not open themselves.
//
// The one exception is OPENAVC_BIND=0.0.0.0, which every installer before
// this one set on the service. It is dropped, not kept: it holds Settings >
// Network > Accept connections from at every network, the setting's own
// default on an installed system, and leaves it locked. Any other
// OPENAVC_BIND value was set by someone on purpose, so it stays and keeps
// holding that setting.
//
// The previous service's environment is read before the batch file removes
// it, and the merged one is written before start-service.bat starts the new
// one, so the server never starts on the installer's values in place of the
// administrator's. The merge is done here because a value can hold any
// character (OPENAVC_PROGRAMMER_PASSWORD) and the registry holds it exactly;
// a batch file mangles % ! and ", and nssm's own listing is UTF-16.
const
  ServiceParametersKey = 'SYSTEM\CurrentControlSet\Services\OpenAVC\Parameters';
  ServiceEnvironmentValue = 'AppEnvironmentExtra';
  EarlierInstallerBind = '0.0.0.0';

var
  PreviousServiceEnvironment: String;

// The variable's name, upper-cased (Windows names are case-insensitive), or
// '' for an entry that is not NAME=value.
function EnvironmentName(const Entry: String): String;
var
  Equals: Integer;
begin
  Result := '';
  Equals := Pos('=', Entry);
  if Equals > 1 then
    Result := Uppercase(Copy(Entry, 1, Equals - 1));
end;

// Keep in step with the variables install-service.bat sets.
function IsInstallerVariable(const Name: String): Boolean;
begin
  Result := (Name = 'OPENAVC_DATA_DIR') or (Name = 'OPENAVC_LOG_DIR') or
    (Name = 'OPENAVC_PROJECT') or (Name = 'OPENAVC_SERVICE_MANAGED');
end;

// OPENAVC_BIND as earlier installers set it (see above).
function IsEarlierInstallerBind(const Entry: String): Boolean;
begin
  Result := (EnvironmentName(Entry) = 'OPENAVC_BIND') and
    (Copy(Entry, Pos('=', Entry) + 1, Length(Entry)) = EarlierInstallerBind);
end;

// A REG_MULTI_SZ value as read: entries separated by #0.
procedure SplitEnvironment(const Joined: String; var Entries: TArrayOfString);
var
  Rest: String;
  Separator: Integer;
  Entry: String;
begin
  SetArrayLength(Entries, 0);
  Rest := Joined;
  while Rest <> '' do
  begin
    Separator := Pos(#0, Rest);
    if Separator = 0 then
    begin
      Entry := Rest;
      Rest := '';
    end
    else
    begin
      Entry := Copy(Rest, 1, Separator - 1);
      Rest := Copy(Rest, Separator + 1, Length(Rest));
    end;
    if Entry <> '' then
    begin
      SetArrayLength(Entries, GetArrayLength(Entries) + 1);
      Entries[GetArrayLength(Entries) - 1] := Entry;
    end;
  end;
end;

// The installer's fresh environment, with every administrator's variable from
// the previous one in place of the installer's default or added after it.
function MergeServiceEnvironment(const Previous, Fresh: String): String;
var
  Kept, Merged: TArrayOfString;
  I, J: Integer;
  Name: String;
  Replaced: Boolean;
begin
  SplitEnvironment(Fresh, Merged);
  SplitEnvironment(Previous, Kept);
  for I := 0 to GetArrayLength(Kept) - 1 do
  begin
    Name := EnvironmentName(Kept[I]);
    if (Name <> '') and not IsInstallerVariable(Name) and
      not IsEarlierInstallerBind(Kept[I]) then
    begin
      Replaced := False;
      for J := 0 to GetArrayLength(Merged) - 1 do
      begin
        if EnvironmentName(Merged[J]) = Name then
        begin
          Merged[J] := Kept[I];
          Replaced := True;
        end;
      end;
      if not Replaced then
      begin
        SetArrayLength(Merged, GetArrayLength(Merged) + 1);
        Merged[GetArrayLength(Merged) - 1] := Kept[I];
      end;
    end;
  end;
  Result := '';
  for I := 0 to GetArrayLength(Merged) - 1 do
  begin
    if I > 0 then
      Result := Result + #0;
    Result := Result + Merged[I];
  end;
end;

procedure RememberServiceEnvironment();
begin
  if not RegQueryMultiStringValue(HKLM, ServiceParametersKey, ServiceEnvironmentValue,
    PreviousServiceEnvironment) then
    PreviousServiceEnvironment := '';
end;

procedure KeepAdministratorEnvironment();
var
  Fresh: String;
begin
  if PreviousServiceEnvironment = '' then
    Exit;
  if not RegQueryMultiStringValue(HKLM, ServiceParametersKey, ServiceEnvironmentValue, Fresh) then
    Exit;
  RegWriteMultiStringValue(HKLM, ServiceParametersKey, ServiceEnvironmentValue,
    MergeServiceEnvironment(PreviousServiceEnvironment, Fresh));
end;

// Setting up the service.
//
// install-service.bat removes the previous service and creates this one,
// the administrator's variables are put back on it (above), and
// start-service.bat starts it. They run from here, first in the post-install
// step (where the Run section's programs ran, once the files are in place),
// because Setup ignores the exit code of a program that section starts. When
// the service was not set up, OpenAVC is not running:
// - an install run by hand says so in a message, and its Finish page offers
//   no link to the server (CurPageChanged);
// - Setup exits with ServiceNotSetUpExitCode, which a deployment tool that
//   runs it silently reads as a failed install (GetCustomSetupExitCode);
// - the failure is recorded as an update that did not apply and will not be
//   tried again: apply-update.retry, the record installer/apply-lib.sh writes
//   on Linux and the Mac, which the next start reads
//   (UpdateManager.get_deferred_update in openavc/updater/manager.py). If an
//   earlier version is started instead, its Updates page says this one was
//   not installed, and why.
// An install whose service is set up drops the record when it names this
// version, which is then installed. One naming another version stays: an
// earlier installer run to get the system going again leaves it for its
// server to read, and a server ignores one that is not newer than itself.
const
  ServiceDataDir = '{commonappdata}\OpenAVC';
  ServiceRecordName = 'apply-update.retry';
  // install-service.bat's exit code when Windows was still removing the
  // previous service; any other is reported as the service not set up.
  ServiceStillBeingRemoved = 2;
  ServiceNotStarted = 3;
  // Setup's own codes are 1 to 8.
  ServiceNotSetUpExitCode = 9;

var
  // 0 while the service is set up, else the code of the step that failed.
  ServiceFailure: Integer;

// Why the service was not set up, as the update record gives it. The Updates
// page reads it after "because it".
function ServiceFailureReason(Code: Integer): String;
begin
  if Code = ServiceStillBeingRemoved then
    Result := 'could not set up the OpenAVC Windows service while Windows was still removing the previous one'
  else
    Result := 'could not set up the OpenAVC Windows service';
end;

function ServiceFailureMessage(Code: Integer): String;
begin
  Result := 'OpenAVC was installed, but its Windows service could not be set up, so OpenAVC is not running.' + #13#10#13#10;
  if Code = ServiceStillBeingRemoved then
    Result := Result + 'Windows was still removing the previous OpenAVC service. ' +
      'Close the Services window if it is open, then run this installer again.'
  else
    Result := Result + 'Run this installer again. If this message comes back, ' +
      'restart the computer and run the installer once more.';
end;

// S as the text of a JSON string in plain ASCII: a quote and a backslash
// escaped, and anything outside printable ASCII as \u and its UTF-16 unit.
function JsonText(const S: String): String;
var
  I, Code: Integer;
begin
  Result := '';
  for I := 1 to Length(S) do
  begin
    Code := Ord(S[I]);
    if (Code = 34) or (Code = 92) then
      Result := Result + '\' + S[I]
    else if (Code < 32) or (Code > 126) then
      Result := Result + '\u' + Format('%.4x', [Code])
    else
      Result := Result + S[I];
  end;
end;

// The record of an update that did not apply, in the shape
// UpdateManager.get_deferred_update reads; never made where no data folder is
// (a first install, with nothing earlier to start). SaveStringToFile writes
// the system code page, so the reason goes in as plain ASCII (JsonText): a
// file's path can hold any character.
procedure RecordNotApplied(const DataDir, Version, Reason: String);
begin
  if not DirExists(DataDir) then
    Exit;
  SaveStringToFile(DataDir + '\' + ServiceRecordName,
    '{"to_version": "' + Version + '", "attempts": 1, "reason": "' +
    JsonText(Reason) + '", "final": true}', False);
end;

procedure RecordServiceFailure(const DataDir, Version: String; Code: Integer);
begin
  RecordNotApplied(DataDir, Version, ServiceFailureReason(Code));
end;

// Drops the record when it names Version (RecordServiceFailure's shape).
procedure DropServiceRecordFor(const DataDir, Version: String);
var
  Text: AnsiString;
begin
  if LoadStringFromFile(DataDir + '\' + ServiceRecordName, Text) and
    (Pos('"to_version": "' + Version + '"', String(Text)) > 0) then
    DeleteFile(DataDir + '\' + ServiceRecordName);
end;

procedure ServiceNotSetUp(const DataDir: String; Code: Integer);
begin
  ServiceFailure := Code;
  Log(Format('The OpenAVC service was not set up (step code %d)', [Code]));
  RecordServiceFailure(DataDir, '{#MyAppVersion}', Code);
  if not WizardSilent() then
    MsgBox(ServiceFailureMessage(Code), mbCriticalError, MB_OK);
end;

// A service script's exit code, or -1 when it could not be run.
function RunServiceScript(const Script, Parameters: String): Integer;
var
  ResultCode: Integer;
begin
  if not Exec(ExpandConstant('{app}\') + Script, Parameters, '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode) then
    ResultCode := -1;
  Result := ResultCode;
end;

procedure SetUpService();
var
  App, DataDir: String;
  Code: Integer;
begin
  App := ExpandConstant('{app}');
  DataDir := ExpandConstant(ServiceDataDir);
  WizardForm.StatusLabel.Caption := 'Installing OpenAVC service...';
  RememberServiceEnvironment();
  Code := RunServiceScript('install-service.bat', AddQuotes(App) + ' ' + AddQuotes(DataDir));
  if Code <> 0 then
  begin
    ServiceNotSetUp(DataDir, Code);
    Exit;
  end;
  KeepAdministratorEnvironment();
  WizardForm.StatusLabel.Caption := 'Starting OpenAVC service...';
  if RunServiceScript('start-service.bat', AddQuotes(App)) <> 0 then
    ServiceNotSetUp(DataDir, ServiceNotStarted)
  else
    DropServiceRecordFor(DataDir, '{#MyAppVersion}');
end;

function ServiceIsSetUp(): Boolean;
begin
  Result := ServiceFailure = 0;
end;

// The Finish page's link to the server, unticked and greyed out when the
// service was not set up. Setup reads a Check on the page's programs before
// the post-install step (seen on Inno Setup 6), so one cannot leave it out.
const
  BrowserLinkDescription = 'Open Programmer IDE in browser';

procedure CurPageChanged(CurPageID: Integer);
var
  I: Integer;
begin
  if (CurPageID <> wpFinished) or ServiceIsSetUp() then
    Exit;
  for I := 0 to WizardForm.RunList.Items.Count - 1 do
    if WizardForm.RunList.ItemCaption[I] = BrowserLinkDescription then
    begin
      WizardForm.RunList.Checked[I] := False;
      WizardForm.RunList.ItemEnabled[I] := False;
      Log('The Finish page offers no link to the server: the OpenAVC service was not set up');
    end;
end;

function GetCustomSetupExitCode(): Integer;
begin
  if ServiceFailure <> 0 then
    Result := ServiceNotSetUpExitCode
  else
    Result := 0;
end;

// The starter project is put in place by the server's first start, never
// here: a reinstall over a system whose project file went missing must leave
// the server to start the project's newest backup instead.

// Cache the running installer for future rollback.
// Without this, the first update has no cached installer to roll back to.
procedure CacheInstallerForRollback();
var
  CacheDir: String;
  VersionedName: String;
begin
  CacheDir := ExpandConstant('{commonappdata}\OpenAVC\update-cache');
  VersionedName := 'OpenAVC-Setup-{#MyAppVersion}.exe';
  if not DirExists(CacheDir) then
    ForceDirectories(CacheDir);
  if not FileExists(CacheDir + '\' + VersionedName) then
    FileCopy(ExpandConstant('{srcexe}'), CacheDir + '\' + VersionedName, False);
end;

// Stop the NSSM service and kill processes BEFORE file copy.
// Without this, openavc-server.exe is locked and Inno Setup silently
// skips it during /VERYSILENT upgrades — the update "succeeds" but
// the old binary remains. Then every file another program still holds is
// moved aside (Files another program holds, above); one that cannot be
// stops the install here, before anything is replaced.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  App, NssmPath, Held: String;
begin
  Result := '';
  NeedsRestart := False;
  App := ExpandConstant('{app}');
  NssmPath := App + '\nssm.exe';
  if FileExists(NssmPath) then
  begin
    Exec(NssmPath, 'stop OpenAVC', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    ServiceStopped := True;
  end;
  Exec('taskkill.exe', '/F /IM openavc-server.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  // taskkill answers 0 when it stopped one and 128 when none was running.
  Exec('taskkill.exe', '/F /IM openavc-tray.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  TrayWasRunning := (ResultCode = 0);
  WaitUntilReplaceable(App + '\openavc-server.exe');
  WaitUntilReplaceable(App + '\openavc-tray.exe');
  Held := MoveHeldFilesAside(App);
  if Held <> '' then
  begin
    Log('Not installed: another program is using ' + Held);
    RecordNotApplied(ExpandConstant(ServiceDataDir), '{#MyAppVersion}', HeldFileReason(Held));
    StartAgainWhatWasStopped();
    Result := HeldFileMessage(Held);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    ClearBundle(ExpandConstant('{app}\_internal'));
  if CurStep = ssPostInstall then
  begin
    InstallFinished := True;
    SetUpService();
    AddFirewallRule();
    CacheInstallerForRollback();
  end;
  // An install with its wizard showing starts the tray from [Run] instead.
  if (CurStep = ssDone) and WizardSilent() and TrayWasRunning then
    StartTray(ExpandConstant('{app}\openavc-tray.exe'));
end;

// An install that stopped part way through its files (cancelled, or a file it
// could not write) starts again what PrepareToInstall stopped. What it had
// already replaced stays, so the server may not start until the installer
// is run again.
procedure DeinitializeSetup();
begin
  if not InstallFinished then
    StartAgainWhatWasStopped();
end;

procedure RemoveAppDirLeftovers();
var
  AppDir: String;
begin
  // Remove empty directories the server may have created at runtime
  // inside the bundle (e.g., _internal/saved_projects/, _internal/projects/default/themes/)
  AppDir := ExpandConstant('{app}');
  DelTree(AppDir + '\_internal', True, False, True);
  RemoveDir(AppDir + '\_internal');
  RemoveDir(AppDir);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    RemoveFirewallRule();
    RemovePluginFirewallRules();
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    DeleteMovedAside(ExpandConstant('{app}'));
    RemoveAppDirLeftovers();
  end;
end;
