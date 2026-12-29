<#
.SYNOPSIS
    ThaiCode v2.1.1 Clean-VM / Local E2E Installer QA Suite (E2E-01 through E2E-06).

.DESCRIPTION
    Verifies the Windows Per-User Installer (`thc-setup-win-x64.exe`):
      - E2E-01: Per-User silent install (no UAC), binary present & installer < 50 MB
      - E2E-02: User PATH (`REG_EXPAND_SZ`), CLI Contract v1.0 (`version`, `doctor`, Thai UTF-8 I/O, BOM stdin, exit codes 0/64/65/124)
      - E2E-03: `.thc` file association (`HKCU\Software\Classes\.thc` -> `ThcLang.Script.1`)
      - E2E-04: Idempotent upgrade/reinstall leaves ZERO duplicate User PATH entries
      - E2E-05: Clean uninstall removes files, PATH entry, and ProgId (only when `-RunUninstall` is specified)
      - E2E-06: Windows Defender (`MpCmdRun.exe`) custom scan reports 0 threats

    Pure-ASCII UTF-8 No-BOM source (Thai test fixtures are decoded from UTF-8 Base64
    at runtime so Windows PowerShell 5.1 never suffers CP874/Windows-1252 mojibake).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath,

    [string]$ExpectedVersion = "2.1.1",

    [string]$ExpectedLangSpec = "2.0.0",

    [string]$LogDir = "",

    [switch]$RunUninstall,

    [switch]$SkipDefenderScan
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Ensure UTF-8 No-BOM console I/O without leaking PYTHONPATH into installed binary tests
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONUTF8 -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONIOENCODING -ErrorAction SilentlyContinue
chcp 65001 | Out-Null
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

function Decode-Utf8Base64 {
    param([string]$B64)
    return [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($B64))
}

$installDir = Join-Path $env:LOCALAPPDATA "Programs\ThcLang"
$binDir = Join-Path $installDir "bin"
$thcExe = Join-Path $binDir "thc.exe"
$uninstallerExe = Join-Path $installDir "unins000.exe"

if (-not $LogDir) {
    $LogDir = Join-Path $env:TEMP ("thaicode-e2e-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$script:TestResults = @()
function Assert-Check {
    param(
        [string]$Id,
        [string]$Title,
        [bool]$Condition,
        [string]$Detail
    )
    $status = if ($Condition) { "PASS" } else { "FAIL" }
    Write-Host "[$status] $Id :: $Title -- $Detail"
    $script:TestResults += [pscustomobject]@{
        Id     = $Id
        Title  = $Title
        Passed = $Condition
        Detail = $Detail
    }
}

function Get-UserPathInfo {
    $regKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $false)
    if ($null -eq $regKey) {
        return [pscustomobject]@{ ValueKind = "None"; RawValue = ""; Matches = @() }
    }
    try {
        $kind = $regKey.GetValueKind("Path").ToString()
        $raw = $regKey.GetValue("Path", "", [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $parts = @($raw -split ";" | Where-Object { $_.Trim() -ne "" })
        $normExp = $binDir.TrimEnd("\").ToUpperInvariant()
        $normUnexp = "%LOCALAPPDATA%\PROGRAMS\THCLANG\BIN"
        $matches = @($parts | Where-Object {
            $n = $_.Trim().TrimEnd("\").ToUpperInvariant()
            ($n -eq $normExp) -or ($n -eq $normUnexp)
        })
        return [pscustomobject]@{ ValueKind = $kind; RawValue = $raw; Matches = $matches }
    }
    finally {
        $regKey.Close()
    }
}

Write-Host "=== ThaiCode E2E Installer QA ==="
Write-Host "Shell     : $($PSVersionTable.PSEdition) $($PSVersionTable.PSVersion)"
Write-Host "Installer : $InstallerPath"
Write-Host "LogDir    : $LogDir"

# E2E-01: Per-User Silent Install & Size Guard (< 50 MB)
$installerItem = Get-Item -LiteralPath $InstallerPath
$sizeMb = [Math]::Round($installerItem.Length / 1MB, 2)
$log1 = Join-Path $LogDir "install-run1.log"
$proc1 = Start-Process -FilePath $installerItem.FullName -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=$log1" -Wait -PassThru
$exeExists = Test-Path -LiteralPath $thcExe
Assert-Check "E2E-01" "Per-User Silent Install (< 50 MB, zero UAC)" `
    (($proc1.ExitCode -eq 0) -and $exeExists -and ($sizeMb -lt 50)) `
    "exit=$($proc1.ExitCode) size=${sizeMb}MB exeExists=$exeExists"

# E2E-02: User PATH REG_EXPAND_SZ + CLI Contract v1.0 & Thai I/O Matrix
$pathInfo1 = Get-UserPathInfo
$pathOk = ($pathInfo1.ValueKind -eq "ExpandString") -and ($pathInfo1.Matches.Count -eq 1)

$verRaw = (& $thcExe version --json) -join "`n"
$verEc = $LASTEXITCODE
$verObj = $null
try { $verObj = $verRaw | ConvertFrom-Json } catch {}
$verOk = ($verEc -eq 0) -and ($null -ne $verObj) -and ($verObj.tool.version -eq $ExpectedVersion) -and ($verObj.lang_spec -eq $ExpectedLangSpec) -and ($verObj.cli_contract -eq "1.0")

$docRaw = (& $thcExe doctor --json) -join "`n"
$docEc = $LASTEXITCODE
$docObj = $null
try { $docObj = $docRaw | ConvertFrom-Json } catch {}
$docOk = ($docEc -eq 0) -and ($null -ne $docObj) -and ($docObj.ok -eq $true) -and ($docObj.command -eq "doctor")

$thaiExpected = Decode-Utf8Base64 "4LiB4Lix4LmL4LiHIOC4nOC4ueC5ieC5g+C4q+C4jeC5iCDguJnguYnguLPguJTguLfguYjguKE="
$thaiCmd = Decode-Utf8Base64 "4LmB4Liq4LiU4LiHKCfguIHguLHguYvguIcg4Lic4Li54LmJ4LmD4Lir4LiN4LmIIOC4meC5ieC4s+C4lOC4t+C5iOC4oScp"
$thaiOut = ((& $thcExe -c $thaiCmd) -join "`n").Trim()
$thaiEc = $LASTEXITCODE
$thaiOk = ($thaiEc -eq 0) -and ($thaiOut -eq $thaiExpected)

$bomCode = Decode-Utf8Base64 "4LmB4Liq4LiU4LiHKCLguKrguKfguLHguKrguJTguLUtQk9NLTEuMCIp"
$bomExpected = Decode-Utf8Base64 "4Liq4Lin4Lix4Liq4LiU4Li1LUJPTS0xLjA="
$bomInput = [char]0xFEFF + $bomCode
$bomOut = (($bomInput | & $thcExe run -) -join "`n").Trim()
$bomEc = $LASTEXITCODE
$bomOk = ($bomEc -eq 0) -and ($bomOut -eq $bomExpected)

$badCode = Decode-Utf8Base64 "4LmD4Lir4LmJIOC4gSA9IA=="
$loopCode = Decode-Utf8Base64 "4LiC4LiT4Liw4LiX4Li14LmIIOC4iOC4o+C4tOC4hwogIOC5g+C4q+C5iSB4ID0gMQrguIjguJo="
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $thcExe repl --no-input 2>&1 | Out-Null
$ec64 = $LASTEXITCODE
& $thcExe check --json -c $badCode 2>&1 | Out-Null
$ec65 = $LASTEXITCODE
& $thcExe -c $loopCode --timeout 1 2>&1 | Out-Null
$ec124 = $LASTEXITCODE
$ErrorActionPreference = $prevEap
$exitOk = ($ec64 -eq 64) -and ($ec65 -eq 65) -and ($ec124 -eq 124)

Assert-Check "E2E-02" "PATH REG_EXPAND_SZ, CLI v1.0, doctor & Thai I/O" `
    ($pathOk -and $verOk -and $docOk -and $thaiOk -and $bomOk -and $exitOk) `
    "pathKind=$($pathInfo1.ValueKind) pathMatches=$($pathInfo1.Matches.Count) ver=$verOk doc=$docOk thai=$thaiOk bom=$bomOk exits=$ec64/$ec65/$ec124"

# E2E-03: .thc File Association in HKCU\Software\Classes
$extDefault = (Get-ItemProperty -Path "HKCU:\Software\Classes\.thc" -ErrorAction SilentlyContinue)."(default)"
$openCmd = (Get-ItemProperty -Path "HKCU:\Software\Classes\ThcLang.Script.1\shell\open\command" -ErrorAction SilentlyContinue)."(default)"
$assocOk = ($extDefault -eq "ThcLang.Script.1") -and ($null -ne $openCmd) -and ($openCmd -like "*$thcExe*")
Assert-Check "E2E-03" ".thc File Association (HKA/HKCU Classes)" `
    $assocOk "progId=$extDefault cmdPresent=$($null -ne $openCmd)"

# E2E-04: Idempotent Upgrade / Reinstall (Zero Duplicate PATH Entries & Zero Legacy PyInstaller _internal/*.pyd)
$log2 = Join-Path $LogDir "install-run2.log"
$proc2 = Start-Process -FilePath $installerItem.FullName -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=$log2" -Wait -PassThru
$pathInfo2 = Get-UserPathInfo
$legacyInternalExists = Test-Path -LiteralPath (Join-Path $binDir "_internal")
$legacyPydCount = @(Get-ChildItem -Path $binDir -Filter "*.pyd" -Recurse -ErrorAction SilentlyContinue).Count
Assert-Check "E2E-04" "Idempotent Reinstall/Upgrade (Zero Duplicate PATH & Zero _internal/*.pyd)" `
    (($proc2.ExitCode -eq 0) -and ($pathInfo2.ValueKind -eq "ExpandString") -and ($pathInfo2.Matches.Count -eq 1) -and (-not $legacyInternalExists) -and ($legacyPydCount -eq 0)) `
    "exit=$($proc2.ExitCode) pathKind=$($pathInfo2.ValueKind) pathMatches=$($pathInfo2.Matches.Count) legacyInternal=$legacyInternalExists legacyPyd=$legacyPydCount"

# E2E-06: Windows Defender Custom Scan (run before optional uninstall so installed dir exists)
if ($SkipDefenderScan) {
    Assert-Check "E2E-06" "Windows Defender Scan (Skipped by flag)" $true "skipped"
} else {
    $mpCmdRun = Join-Path $env:ProgramFiles "Windows Defender\MpCmdRun.exe"
    if (Test-Path -LiteralPath $mpCmdRun) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $scanInst = & $mpCmdRun -Scan -ScanType 3 -File $installerItem.FullName 2>&1
        $scanInstEc = $LASTEXITCODE
        $scanDir = & $mpCmdRun -Scan -ScanType 3 -File $binDir 2>&1
        $scanDirEc = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
        Assert-Check "E2E-06" "Windows Defender Custom Scan (0 Threats)" `
            (($scanInstEc -eq 0) -and ($scanDirEc -eq 0)) `
            "installerScanExit=$scanInstEc binDirScanExit=$scanDirEc"
    } else {
        Assert-Check "E2E-06" "Windows Defender Scan (MpCmdRun not found)" $false "MpCmdRun.exe missing"
    }
}

# E2E-05: Clean Uninstall (Clean-VM / Sandbox / CI mode via -RunUninstall)
if ($RunUninstall) {
    $uninsOk = $false
    $detail5 = "uninstaller missing"
    if (Test-Path -LiteralPath $uninstallerExe) {
        $procU = Start-Process -FilePath $uninstallerExe -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
        Start-Sleep -Seconds 1
        $dirGone = -not (Test-Path -LiteralPath $thcExe)
        $pathAfter = Get-UserPathInfo
        $progGone = -not (Test-Path -Path "HKCU:\Software\Classes\ThcLang.Script.1")
        $uninsOk = ($procU.ExitCode -eq 0) -and $dirGone -and ($pathAfter.Matches.Count -eq 0) -and $progGone
        $detail5 = "exit=$($procU.ExitCode) exeGone=$dirGone pathMatches=$($pathAfter.Matches.Count) progIdGone=$progGone"
    }
    Assert-Check "E2E-05" "Clean Uninstall (Zero Leftovers)" $uninsOk $detail5
} else {
    Write-Host "[SKIP] E2E-05 :: Clean Uninstall skipped (pass -RunUninstall in Clean VM / Sandbox / CI)"
}

$passed = @($script:TestResults | Where-Object { $_.Passed }).Count
$total = $script:TestResults.Count
$summaryPath = Join-Path $LogDir "e2e-summary.json"
$jsonReport = ($script:TestResults | ConvertTo-Json -Depth 4) + "`n"
[System.IO.File]::WriteAllText($summaryPath, $jsonReport, [System.Text.UTF8Encoding]::new($false))

Write-Host "=== SUMMARY: $passed/$total passed (Report: $summaryPath) ==="
if ($passed -ne $total) {
    exit 1
}
exit 0
