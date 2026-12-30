# ============================================================
# make_runtime_env.ps1 - rebuild .runtime\win\python from the clean sample
#
# .env holds the pristine upstream environment and is READ ONLY.
# .runtime\win holds the Windows environment: pristine copy + bundled libs.
#
# Java / MinGW, MCP binaries and their notices are provided separately.
#
# Build and verify a sibling first. On success remove only this run's backup.
# -PreserveInstalled copies local training packages into the new interpreter.
# -Plan asks pip for a resolution only, without modifying either interpreter.
#
# Usage:
#   make_runtime_env.ps1 [-Ai|-NoPause] [-Plan|-VerifyOnly|-RefreshNotices]
#                        [-PreserveInstalled]
#                        [-Packages <extra requirements>] [-Source <dir>]
#   -Ai / -NoPause  automation mode: never prompt, no final pause
#   -Packages   additional local packages (not release roots)
#   -Source     source interpreter directory (default: .env\bin\python)
#
# Result:
#   .runtime\win\python                rebuilt interpreter with the requested libs
#   .runtime\win\python\VERSION.txt    what was installed and when
#
# RULE: keep this file ASCII-only.
# ============================================================

[CmdletBinding()]
param(
    [Alias('NoPause')]
    [switch]$Ai,
    [switch]$Plan,
    [switch]$PreserveInstalled,
    [switch]$VerifyOnly,
    [switch]$RefreshNotices,
    [string[]]$Packages = @(),
    [string]$Source = ''
)

$ErrorActionPreference = 'Stop'
$script:ExitCode = 0

# ------------------------------------------------------------
# layout
# ------------------------------------------------------------
$ScriptDir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent (Split-Path -Parent $ScriptDir)
$Requirements = Join-Path $ScriptDir 'requirements.txt'
$Bundle = Join-Path $ScriptDir 'bundle_python.py'
$WorkflowChecks = Join-Path $ScriptDir 'check_workflows.py'
$EnvBin     = Join-Path $ProjectDir '.env\bin'
$RuntimeRoot = Join-Path $ProjectDir '.runtime'
$RuntimeDir = Join-Path $RuntimeRoot 'win'

if ([string]::IsNullOrWhiteSpace($Source)) {
    $Source = Join-Path $EnvBin 'python'
}
$Source  = [IO.Path]::GetFullPath($Source)
$Target  = Join-Path $RuntimeDir 'python'
$Stamp   = (Get-Date -Format 'yyyyMMdd-HHmmss') + "-" + $PID
$Backup  = Join-Path $RuntimeDir "python.old-$Stamp"
$Staging = Join-Path $RuntimeDir "python.new-$Stamp"

# ------------------------------------------------------------
# helpers
# ------------------------------------------------------------
function Write-Step([string]$Text) { Write-Host "[*] $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text)   { Write-Host "[OK] $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "[!] $Text" -ForegroundColor Yellow }
function Write-Fail([string]$Text) { Write-Host "[X] $Text" -ForegroundColor Red }

function Write-TextFile([string]$Path, [string]$Text) {
    # UTF-8 without BOM so consumers never see a stray \ufeff
    [IO.File]::WriteAllText($Path, $Text, [Text.UTF8Encoding]::new($false))
}

function Get-DirStats([string]$Path) {
    $files = Get-ChildItem -LiteralPath $Path -Recurse -File -ErrorAction SilentlyContinue
    $count = ($files | Measure-Object).Count
    $bytes = ($files | Measure-Object -Property Length -Sum).Sum
    if ($null -eq $bytes) { $bytes = 0 }
    [pscustomobject]@{
        Count = $count
        Bytes = [int64]$bytes
        MB    = [math]::Round($bytes / 1MB, 1)
    }
}

# Copy a tree with .NET APIs: much faster than Copy-Item on ~2500 files and
# it keeps the original timestamps.
function Copy-Tree([string]$From, [string]$To) {
    if (-not (Test-Path -LiteralPath $To)) {
        New-Item -ItemType Directory -Path $To -Force | Out-Null
    }
    $rootLength = (Resolve-Path -LiteralPath $From).Path.Length + 1
    Get-ChildItem -LiteralPath $From -Recurse -Force | ForEach-Object {
        $relative = $_.FullName.Substring($rootLength)
        $destPath = Join-Path $To $relative
        if ($_.PSIsContainer) {
            if (-not (Test-Path -LiteralPath $destPath)) {
                New-Item -ItemType Directory -Path $destPath -Force | Out-Null
            }
        } else {
            $destDir = Split-Path -Parent $destPath
            if (-not (Test-Path -LiteralPath $destDir)) {
                New-Item -ItemType Directory -Path $destDir -Force | Out-Null
            }
            [IO.File]::Copy($_.FullName, $destPath, $true)
            $attrs = [IO.File]::GetAttributes($destPath)
            if (($attrs -band [IO.FileAttributes]::ReadOnly) -ne 0) {
                [IO.File]::SetAttributes($destPath, ($attrs -bxor [IO.FileAttributes]::ReadOnly))
            }
            try {
                [IO.File]::SetLastWriteTime($destPath, [IO.File]::GetLastWriteTime($_.FullName))
            } catch {
                # timestamps are cosmetic, never fail the build because of them
            }
        }
    }
}

# Never remove another run's backup or follow links during recursive cleanup.
function Remove-PreviousPython {
    if (-not $MovedOld -or -not $Verified) { throw 'Unsafe cleanup state.' }
    $root = (Resolve-Path -LiteralPath $RuntimeDir).ProviderPath
    $path = (Resolve-Path -LiteralPath $Backup).ProviderPath
    if ($root -ne [IO.Path]::GetFullPath($RuntimeDir) -or
            $path -ne (Join-Path $root "python.old-$Stamp") -or
            ((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            -not (Test-Path -LiteralPath (Join-Path $Target 'python.exe') -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $path 'python.exe') -PathType Leaf)) {
        throw "Refusing to remove an unexpected backup: $path"
    }
    $pending = [Collections.Generic.Stack[IO.DirectoryInfo]]::new()
    $pending.Push([IO.DirectoryInfo]::new($path))
    while ($pending.Count) {
        $dir = $pending.Pop()
        if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Backup contains a directory link: $($dir.FullName)"
        }
        foreach ($item in $dir.EnumerateFileSystemInfos()) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Backup contains a link: $($item.FullName)"
            }
            if ($item -is [IO.DirectoryInfo]) { $pending.Push($item) }
        }
    }
    Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction Stop
    Write-Ok "Removed previous Python: $path"
}

$MovedOld = $false
$Activated = $false
$Verified = $false

function Invoke-Rollback {
    if ($Verified) { return }
    if ($Activated) {
        [IO.Directory]::Move($Target, $Staging)
    }
    if ($MovedOld -and (Test-Path -LiteralPath $Backup) -and
            -not (Test-Path -LiteralPath $Target)) {
        [IO.Directory]::Move($Backup, $Target)
        Write-Warn 'Restored the previous runtime.'
    }
    if (Test-Path -LiteralPath $Staging) {
        Write-Warn "Incomplete staging directory retained for diagnosis: $Staging"
    }
}

# ------------------------------------------------------------
# main
# ------------------------------------------------------------
Write-Host ''
Write-Host '============================================================'
Write-Host ' dlqq-llm-webui - rebuild .runtime\win\python'
Write-Host '============================================================'
Write-Host ''

try {
    Write-Step "Project  : $ProjectDir"
    Write-Step "Source   : $Source"
    Write-Step "Requirements: $Requirements"
    if (([int]$VerifyOnly.IsPresent + [int]$RefreshNotices.IsPresent + [int]$Plan.IsPresent) -gt 1) {
        throw 'Choose only one of -VerifyOnly, -RefreshNotices or -Plan.'
    }
    if ($VerifyOnly -or $RefreshNotices) {
        $Installed = Join-Path $Target 'python.exe'
        if ($RefreshNotices) {
            & $Installed -I -B -X utf8 $Bundle
            if ($LASTEXITCODE -ne 0) { throw 'Could not refresh runtime notices.' }
        }
        & $Installed -I -B -X utf8 -m pip --isolated check
        if ($LASTEXITCODE -ne 0) { throw 'Broken Python dependencies in project runtime.' }
        & $Installed -I -B -X utf8 $Bundle --verify
        if ($LASTEXITCODE -ne 0) { throw 'Runtime verification failed.' }
        & $Installed -I -B -X utf8 $WorkflowChecks $ProjectDir
        if ($LASTEXITCODE -ne 0) { throw 'Offline workflow checks failed.' }
        exit 0
    }
    Write-Step "Packages : $($Packages -join ', ')"
    Write-Host ''

    # ---- 1. validate the pristine source -------------------
    $SourceExe = Join-Path $Source 'python.exe'
    if (-not (Test-Path -LiteralPath $SourceExe)) {
        throw "python.exe not found in the source: $SourceExe`nRestore .env\bin\python (or .env\zip) and retry."
    }

    if (-not (Test-Path -LiteralPath $Requirements -PathType Leaf)) {
        throw "Missing runtime requirements: $Requirements"
    }
    $pipArgs = @('-I', '-B', '-X', 'utf8', '-m', 'pip', '--isolated', 'install',
        '--disable-pip-version-check', '--no-input', '--only-binary=:all:',
        '--no-warn-script-location', '-r', $Requirements) + $Packages
    if ($Plan) {
        & $SourceExe @pipArgs --dry-run --ignore-installed --quiet --report -
        if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the runtime requirements.' }
        exit 0
    }
    $sourceVersion = & $SourceExe -I -B -c "import sys;print(sys.version.split()[0])" 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "The source interpreter failed to start: $SourceExe`n$sourceVersion"
    }
    $sourceVersion = ("$sourceVersion").Trim()
    Write-Ok "Source interpreter: Python $sourceVersion"

    foreach ($dir in @($RuntimeRoot, $RuntimeDir)) {
        if (-not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        if ((Get-Item -LiteralPath $dir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to replace a runtime through a directory link: $dir"
        }
    }

    # ---- 2. construct staging without touching the live runtime ----
    foreach ($dir in @($Staging, $Backup)) {
        if ((Split-Path -Parent ([IO.Path]::GetFullPath($dir))) -ne $RuntimeDir -or
                (Test-Path -LiteralPath $dir)) { throw "Unexpected runtime path: $dir" }
    }
    if (Test-Path -LiteralPath $Target) {
        if ((Get-Item -LiteralPath $Target).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'The active Python directory must not be a directory link.'
        }
        if ($PreserveInstalled) {
            $oldVersion = & (Join-Path $Target 'python.exe') -I -B -c "import sys;print(sys.version.split()[0])"
            if ($LASTEXITCODE -ne 0 -or "$oldVersion".Trim() -ne $sourceVersion) {
                throw 'Preserving existing packages requires the same Python version.'
            }
        }
    }

    # ---- 3. copy interpreter and optionally retain local packages ----
    Write-Step "Copying Python $sourceVersion -> $Staging"
    Copy-Tree $Source $Staging
    if ($PreserveInstalled -and (Test-Path -LiteralPath $Target)) {
        foreach ($child in @('Lib\site-packages', 'Scripts', 'share')) {
            $from = Join-Path $Target $child
            if (Test-Path -LiteralPath $from) {
                Write-Step "Keeping $child"
                Copy-Tree $from (Join-Path $Staging $child)
            }
        }
    }
    $staged = Get-DirStats $Staging
    Write-Ok ("Copied {0} files ({1} MB)." -f $staged.Count, $staged.MB)

    # ---- 4. install the third-party libraries --------------
    $StagingExe = Join-Path $Staging 'python.exe'
    Write-Step 'Installing reviewed runtime requirements and additional local packages.'
    & $StagingExe @pipArgs
    $pipExit = $LASTEXITCODE
    Write-Host ''

    if ($pipExit -ne 0) {
        throw "pip install failed with exit code $pipExit. Check the network / proxy settings and retry."
    }
    Write-Ok 'Packages installed.'

    # ---- 5. validate the staged interpreter before switching ----
    & $StagingExe -I -B -X utf8 -m pip --isolated check
    if ($LASTEXITCODE -ne 0) { throw 'Broken Python dependencies in staging.' }
    & $StagingExe -I -B -X utf8 $Bundle --stage
    if ($LASTEXITCODE -ne 0) { throw 'Runtime import or license check failed.' }
    & $StagingExe -I -B -X utf8 $WorkflowChecks $ProjectDir
    if ($LASTEXITCODE -ne 0) { throw 'Offline workflow checks failed in staging.' }

    # ---- 6. record the actual installed versions, without local paths ----
    $installed = & $StagingExe -I -B -c "import importlib.metadata as m;print(', '.join(sorted(d.name+'=='+d.version for d in m.distributions())))"
    if ($LASTEXITCODE -ne 0) { throw 'Cannot enumerate installed packages.' }

    $final = Get-DirStats $Staging
    $versionText = @(
        "Python $sourceVersion",
        "built $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')",
        "files $($final.Count), size $($final.MB) MB",
        "packages $installed"
    ) -join "`r`n"
    Write-TextFile (Join-Path $Staging 'VERSION.txt') ($versionText + "`r`n")
    Write-Ok 'VERSION.txt written.'

    # ---- 7. rename atomically within .runtime\win, then check the final path ----
    if (Test-Path -LiteralPath $Target) {
        [IO.Directory]::Move($Target, $Backup)
        $MovedOld = $true
    }
    [IO.Directory]::Move($Staging, $Target)
    $Activated = $true
    & (Join-Path $Target 'python.exe') -I -B -X utf8 $Bundle --verify
    if ($LASTEXITCODE -ne 0) { throw 'Verification failed after activating Python.' }
    $Verified = $true
    Write-Ok "New environment activated: $Target"
    if ($MovedOld) {
        try {
            Remove-PreviousPython
        } catch {
            # Cleanup may already have removed files. Never restore a partial backup.
            Write-Warn "The new Python is active. Could not fully remove $Backup"
            throw
        }
    }

    Write-Host ''
    Write-Host '============================================================'
    Write-Host ' Done.'
    Write-Host '============================================================'
    Write-Host " Python  : $Target\python.exe"
    Write-Host " Version : $sourceVersion"
    Write-Host " Files   : $($final.Count) ($($final.MB) MB)"
    Write-Host ''
}
catch {
    Write-Host ''
    Write-Fail $_.Exception.Message
    Invoke-Rollback
    $script:ExitCode = 1
}
finally {
    if (-not $Ai) {
        Write-Host ''
        Read-Host 'Press Enter to continue' | Out-Null
    }
}

exit $script:ExitCode
