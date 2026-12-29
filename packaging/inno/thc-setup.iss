; ThaiCode (thc) v2.1.1 — Windows Per-User Native Rust Installer (Inno Setup 6)
; Preserves exact v0.9.0 AppId for seamless idempotent in-place upgrades (`v1.2.0 -> v2.0.0`).
; Automatically purges legacy PyInstaller `_internal/` and `*.pyd` during upgrade.
; Build output MUST stay strictly outside cloud-synced folders.

#define MyAppName "ThaiCode"
#define MyAppVersion "2.1.1"
#define MyAppVersionFull "2.1.1.0"
#define MyAppPublisher "ThaiCode Project"
#define MyAppURL "https://thaicode.pages.dev/"
#define MyAppExeName "thc.exe"
#define MyProgId "ThcLang.Script.1"

#ifndef SourceDistDir
  #define SourceDistDir "..\..\dist\thc"
#endif
#ifndef OutputDistDir
  #define OutputDistDir "..\..\dist\installer"
#endif

[Setup]
; LOCKED AppId from v0.9.0 — NEVER change so upgrades replace in-place cleanly.
AppId={{8E9A7C4F-3B2D-4D6A-9E15-7C8F1A2B3D09}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} (thc)
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\ThcLang
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ChangesEnvironment=yes
ChangesAssociations=yes
WizardStyle=modern dynamic
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDistDir}
OutputBaseFilename=thc-setup-win-x64
Compression=lzma2/max
SolidCompression=yes
VersionInfoVersion={#MyAppVersionFull}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} (thc) v{#MyAppVersion} Per-User Installer
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoCopyright=Dual-licensed under MIT OR Apache-2.0
UninstallDisplayIcon={app}\bin\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion} (thc)

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[InstallDelete]
; Purge legacy Python/PyInstaller v0.9.0-v1.2.0 artifacts on in-place upgrade to single-binary Rust v2.0.0
Type: filesandordirs; Name: "{app}\bin\_internal"
Type: files; Name: "{app}\bin\*.pyd"
Type: files; Name: "{app}\bin\python3*.dll"
Type: files; Name: "{app}\bin\sqlite3.dll"

[Files]
Source: "{#SourceDistDir}\*"; DestDir: "{app}\bin"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; File association .thc -> ThcLang.Script.1 via HKA\Software\Classes (resolves to HKCU under PrivilegesRequired=lowest; never HKCR)
Root: HKA; Subkey: "Software\Classes\.thc\OpenWithProgids"; ValueType: string; ValueName: "{#MyProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.thc"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"
Root: HKA; Subkey: "Software\Classes\{#MyProgId}"; ValueType: string; ValueName: ""; ValueData: "ThaiCode Script"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\{#MyProgId}"; ValueType: string; ValueName: "FriendlyTypeName"; ValueData: "ThaiCode Script (.thc)"
Root: HKA; Subkey: "Software\Classes\{#MyProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\bin\{#MyAppExeName},0"
; Keep console open on double-click so Thai UTF-8 output stays readable before closing
Root: HKA; Subkey: "Software\Classes\{#MyProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: "cmd.exe /c ""chcp 65001 >nul & ""{app}\bin\{#MyAppExeName}"" ""%1"" & echo. & pause"""

[Code]
const
  EnvKey = 'Environment';
  PathValueName = 'Path';
  MaxSafePathLen = 2047;
  ProgIdName = 'ThcLang.Script.1';

function StripTrailingBackslash(const S: string): string;
begin
  Result := Trim(S);
  while (Length(Result) > 1) and (Result[Length(Result)] = '\') do
    Delete(Result, Length(Result), 1);
end;

function PathEntryMatches(const Entry, ExpandTarget, UnexpandedTarget: string): Boolean;
var
  NormEntry, NormExp, NormUnexp: string;
begin
  NormEntry := Uppercase(StripTrailingBackslash(Entry));
  NormExp := Uppercase(StripTrailingBackslash(ExpandTarget));
  NormUnexp := Uppercase(StripTrailingBackslash(UnexpandedTarget));
  Result := (NormEntry = NormExp) or (NormEntry = NormUnexp);
end;

procedure AddBinToUserPath();
var
  CurrentPath, Entry, NewPath, ExpandedBin, UnexpandedBin, Rest: string;
  SemiPos: Integer;
  AlreadyPresent: Boolean;
begin
  ExpandedBin := ExpandConstant('{app}\bin');
  UnexpandedBin := '%LOCALAPPDATA%\Programs\ThcLang\bin';

  if not RegQueryStringValue(HKEY_CURRENT_USER, EnvKey, PathValueName, CurrentPath) then
    CurrentPath := '';

  AlreadyPresent := False;
  Rest := CurrentPath;
  while Length(Rest) > 0 do
  begin
    SemiPos := Pos(';', Rest);
    if SemiPos > 0 then
    begin
      Entry := Copy(Rest, 1, SemiPos - 1);
      Delete(Rest, 1, SemiPos);
    end
    else
    begin
      Entry := Rest;
      Rest := '';
    end;
    if PathEntryMatches(Entry, ExpandedBin, UnexpandedBin) then
    begin
      AlreadyPresent := True;
      Break;
    end;
  end;

  if AlreadyPresent then
    Exit;

  // Prefer %LOCALAPPDATA% form when installed to default per-user path; otherwise use expanded app\bin
  if Uppercase(StripTrailingBackslash(ExpandedBin)) = Uppercase(StripTrailingBackslash(ExpandConstant('{localappdata}\Programs\ThcLang\bin'))) then
    Entry := UnexpandedBin
  else
    Entry := ExpandedBin;

  if CurrentPath = '' then
    NewPath := Entry
  else if CurrentPath[Length(CurrentPath)] = ';' then
    NewPath := CurrentPath + Entry
  else
    NewPath := CurrentPath + ';' + Entry;

  if Length(NewPath) > MaxSafePathLen then
  begin
    Log('WARNING: User PATH would exceed 2047 characters (' + IntToStr(Length(NewPath)) + '); skipping PATH modification to avoid truncation.');
    if not WizardSilent then
      MsgBox('Could not add thc to User PATH automatically because the resulting PATH length would exceed 2,047 characters (existing PATH was not modified).' + #13#10 + 'Please add this directory manually: ' + Entry, mbInformation, MB_OK);
    Exit;
  end;

  { Always write REG_EXPAND_SZ so %LOCALAPPDATA% expands properly }
  RegWriteExpandStringValue(HKEY_CURRENT_USER, EnvKey, PathValueName, NewPath);
end;

procedure RemoveBinFromUserPath();
var
  CurrentPath, Entry, NewPath, ExpandedBin, UnexpandedBin, Rest: string;
  SemiPos: Integer;
  Changed: Boolean;
begin
  ExpandedBin := ExpandConstant('{app}\bin');
  UnexpandedBin := '%LOCALAPPDATA%\Programs\ThcLang\bin';

  if not RegQueryStringValue(HKEY_CURRENT_USER, EnvKey, PathValueName, CurrentPath) then
    Exit;

  NewPath := '';
  Changed := False;
  Rest := CurrentPath;
  while Length(Rest) > 0 do
  begin
    SemiPos := Pos(';', Rest);
    if SemiPos > 0 then
    begin
      Entry := Copy(Rest, 1, SemiPos - 1);
      Delete(Rest, 1, SemiPos);
    end
    else
    begin
      Entry := Rest;
      Rest := '';
    end;

    if Trim(Entry) = '' then
      Continue;

    if PathEntryMatches(Entry, ExpandedBin, UnexpandedBin) then
    begin
      Changed := True;
      Continue;
    end;

    if NewPath = '' then
      NewPath := Entry
    else
      NewPath := NewPath + ';' + Entry;
  end;

  if Changed then
    RegWriteExpandStringValue(HKEY_CURRENT_USER, EnvKey, PathValueName, NewPath);
end;

procedure SafeCleanupFileAssociation();
var
  CurrentDefault: string;
begin
  { Only remove .thc (Default) if it still points to our ProgID }
  if RegQueryStringValue(HKEY_CURRENT_USER, 'Software\Classes\.thc', '', CurrentDefault) then
  begin
    if Uppercase(Trim(CurrentDefault)) = Uppercase(ProgIdName) then
      RegDeleteValue(HKEY_CURRENT_USER, 'Software\Classes\.thc', '');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    AddBinToUserPath();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    RemoveBinFromUserPath();
    SafeCleanupFileAssociation();
  end;
end;
