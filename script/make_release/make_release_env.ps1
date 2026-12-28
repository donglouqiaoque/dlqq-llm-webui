# ============================================================
# make_release_env.ps1 - build the shippable release package
#
# .runtime is the full working environment.
# .release only carries what an end user needs, plus every license file.
#
# Layout produced:
#   .release\dlw-<version>\
#       bin\    the payload that goes into the archive
#       zip\    dlw-<version>-win-x86_64-bin.tar.xz
#       exe\    dlw-<version>-win-x86_64-installer.exe
#   .release\.iss_files\
#       dlw-<version>-installer.iss   generated installer script fed to ISCC
#
# Steps:
#   0. build the launcher (compile_start\compile_start_exe.bat -ai)
#   1. read project_name / version from code\config\version.json
#   2. rename current output directories unless explicitly skipped
#   3. create the requested bin / zip / exe directories
#   4. jlink a minimal JRE from .runtime\java\jmods -> bin\.runtime\java
#   5. copy the Java license material                  -> bin\.runtime\java\legal
#   6. copy the minimal Python runtime                 -> bin\.runtime\python
#   7. copy the Python license material                -> bin\.runtime\python\licenses
#   8. copy the MCP dependency jars                    -> bin\.runtime\libs
#   9. copy WebUI and MCP license directories           -> bin\licenses, bin\.runtime\licenses
#  10. copy the jar, launcher, code, web, properties,
#      and the MCP server notice                      -> bin\, bin\.runtime\
#  11. copy LICENSE and THIRD-PARTY-NOTICES.txt        -> bin\
#  12. archive bin as tar.xz (LZMA2, falls back to zip)-> zip\
#  13. generate installer.iss from installer.iss.template,
#      then build the installer with Inno Setup       -> .release\.iss_files, exe\
#  14. delete the *.old-* folders
#
# The release keeps the project's .runtime layout because the application
# resolves its bundled Python, Java and MCP jar relative to the project root:
#   <root>\.runtime\python\python.exe
#   <root>\.runtime\java\bin\java.exe
#   <root>\.runtime\dlqq_mcp_server.jar
#   <root>\.runtime\default_workspace
#
# Only changed output directories participate in rollback.
# A failure in step 0 leaves .release completely untouched.
#
# Usage:
#   make_release_env.ps1 [-Ai|-NoPause] [-Iscc <path>] [-BuildScript <path>]
#                        [-SkipBuild] [-SkipInstaller] [-SkipZip] [-AuditOnly]
#
#   -Ai / -NoPause  automation mode: never prompt, no final pause
#   -Iscc           Inno Setup compiler path; auto-detected from PATH when empty
#   -BuildScript    launcher build script (default: compile_start_exe.bat)
#   -SkipBuild      package the existing .runtime\start.exe
#   -SkipInstaller  build bin and zip only, do not build the installer
#   -SkipZip        build bin and installer only, do not build the archive
#
# -AuditOnly verifies existing inputs without compiling, linking or packaging.
# The runtime and release share make_runtime/requirements.txt and constraints.txt.
# Python site-packages are selected by wheel ownership, not directory prefixes.
#
# RULE: this file must stay pure ASCII (no BOM, no non-ASCII characters).
#       PowerShell 5.1 decodes a BOM-less script with the ANSI code page, so any
#       localized text here would be garbled. All localized installer text lives
#       in installer.iss.template, which is UTF-8 with a BOM.
# ============================================================

[CmdletBinding()]
param(
    [Alias('NoPause')]
    [switch]$Ai,
    [switch]$AuditOnly,
    [string]$Iscc = '',
    [string]$BuildScript = '',
    [switch]$SkipBuild,
    [switch]$SkipInstaller,
    [switch]$SkipZip
)

$ErrorActionPreference = 'Stop'
$script:ExitCode = 0

Add-Type -AssemblyName System.IO.Compression | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem | Out-Null

# ------------------------------------------------------------
# layout
# ------------------------------------------------------------
$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir  = Split-Path -Parent (Split-Path -Parent $ScriptDir)
$RuntimeDir  = Join-Path $ProjectDir '.runtime'
$ReleaseBase = Join-Path $ProjectDir '.release'
$PyExe       = Join-Path $RuntimeDir 'python\python.exe'
$Bundle      = Join-Path $ProjectDir 'script\make_runtime\bundle_python.py'
$WorkflowChecks = Join-Path $ProjectDir 'script\make_runtime\check_workflows.py'
$Audit       = Join-Path $ScriptDir 'audit_notices.py'
$VersionFile = Join-Path $ProjectDir 'code\config\version.json'
# Generated installer scripts live next to the release output.
# installer.iss.template is the source file; generated .iss files are not tracked.
$IssDir      = Join-Path $ReleaseBase '.iss_files'
$StartExe    = Join-Path $RuntimeDir 'start.exe'
$IconFile    = Join-Path $ProjectDir 'script\compile_start\logo.ico'
$IconPng     = Join-Path $ProjectDir 'script\compile_start\logo.png'

# Modules shipped in the trimmed JRE. Keep this aligned with the MCP server.
$JreModules = @(
    'java.base',
    'java.desktop',
    'java.instrument',
    'java.logging',
    'java.management',
    'java.naming',
    'java.net.http',
    'java.prefs',
    'java.scripting',
    'java.security.jgss',
    'java.security.sasl',
    'java.sql',
    'java.sql.rowset',
    'java.transaction.xa',
    'java.xml',
    'java.xml.crypto',
    'jdk.charsets',
    'jdk.crypto.cryptoki',
    'jdk.crypto.ec',
    'jdk.crypto.mscapi',
    'jdk.localedata',
    'jdk.management',
    'jdk.naming.dns',
    'jdk.httpserver',
    'jdk.net',
    'jdk.nio.mapmode',
    'jdk.security.auth',
    'jdk.security.jgss',
    'jdk.unsupported',
    'jdk.unsupported.desktop',
    'jdk.xml.dom',
    'jdk.zipfs'
)

# Keep the stdlib used by the graph, HTTP clients and import-time dependencies.
# Recreate licenses, VERSION.txt and site-packages only from the reviewed closure.
$PythonExcludeDirs = @(
    'tcl',
    'Scripts',
    'include',
    'libs',
    'Lib\tkinter',
    'Lib\idlelib',
    'Lib\turtledemo',
    'Lib\turtle.py',
    'Lib\test',
    'Lib\venv',
    'Lib\__phello__',
    'Lib\site-packages',
    'share',
    'licenses',
    'VERSION.txt'
)

# Glob patterns removed from the copied Python runtime.
$PythonExcludePatterns = @(
    'DLLs\_test*.pyd',
    'DLLs\_ctypes_test.pyd',
    'DLLs\_tkinter.pyd',
    'DLLs\tcl*.dll',
    'DLLs\tk*.dll',
    'DLLs\_tkinter_d.lib',
    'NEWS.txt',
    '**\__pycache__',
    '**\*.pyc',
    '**\*.pyo'
)

# ------------------------------------------------------------
# helpers
# ------------------------------------------------------------
function Write-Step([string]$Text) { Write-Host "[*] $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text)   { Write-Host "[OK] $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "[!] $Text" -ForegroundColor Yellow }
function Write-Fail([string]$Text) { Write-Host "[X] $Text" -ForegroundColor Red }

function Write-TextFileBom([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, [Text.UTF8Encoding]::new($true))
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

function Ensure-Dir([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -ItemType Directory -Path $Path -Force | Out-Null
    }
}

function Copy-OneFile([string]$From, [string]$To) {
    [IO.File]::Copy($From, $To, $true)
    $attrs = [IO.File]::GetAttributes($To)
    if (($attrs -band [IO.FileAttributes]::ReadOnly) -ne 0) {
        [IO.File]::SetAttributes($To, ($attrs -bxor [IO.FileAttributes]::ReadOnly))
    }
    try {
        [IO.File]::SetLastWriteTime($To, [IO.File]::GetLastWriteTime($From))
    } catch {
    }
}

function Copy-Tree([string]$From, [string]$To,
                   [string[]]$ExcludeDir = @(), [string[]]$ExcludePattern = @(),
                   [string]$Prefix = '') {
    Ensure-Dir $To
    :entry foreach ($item in Get-ChildItem -LiteralPath $From -Force) {
        $relative = $Prefix + $item.Name
        if ($item.Name -eq '__pycache__' -or $relative -in $ExcludeDir) { continue }
        foreach ($pattern in $ExcludePattern) {
            if ($relative -like $pattern) { continue entry }
        }
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing a link in release input: $($item.FullName)"
        }
        $destPath = Join-Path $To $item.Name
        if ($item.PSIsContainer) {
            Copy-Tree $item.FullName $destPath $ExcludeDir $ExcludePattern ($relative + '\')
        } else {
            Copy-OneFile $item.FullName $destPath
        }
    }
}

function Remove-Quiet([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    try {
        $root = (Resolve-Path -LiteralPath $ReleaseDir).ProviderPath.TrimEnd('\') + '\'
        $resolved = (Resolve-Path -LiteralPath $Path).ProviderPath
        if (-not $resolved.StartsWith($root, [StringComparison]::OrdinalIgnoreCase) -or
                ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing to clean an unexpected output: $resolved"
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force -ErrorAction Stop
    } catch {
        Write-Warn "Could not remove: $Path"
        Write-Warn $_.Exception.Message
    }
}

function Get-NumericVersion([string]$Version) {
    $value = $Version.Trim() -replace '^[vV]', ''
    $match = [regex]::Match($value, '^\d+(\.\d+){0,3}')
    if (-not $match.Success) { return '1.0.0.0' }
    $parts = $match.Value.Split('.')
    while ($parts.Count -lt 4) { $parts += '0' }
    return ($parts[0..3] -join '.')
}

# Locate ISCC.exe without requiring the caller to know the install path.
# Search order: explicit parameter, PATH, Inno Setup uninstall registry entries,
# then the standard Program Files locations.
function Find-IsccCompiler([string]$ExplicitPath) {
    if (-not [string]::IsNullOrWhiteSpace($ExplicitPath)) {
        return $ExplicitPath
    }
    foreach ($name in @('ISCC.exe', 'ISCC')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($null -ne $command -and -not [string]::IsNullOrWhiteSpace($command.Source)) {
            return $command.Source
        }
    }
    $registryRoots = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'
    )
    foreach ($root in $registryRoots) {
        if (-not (Test-Path -LiteralPath $root)) { continue }
        $keys = Get-ChildItem -LiteralPath $root -ErrorAction SilentlyContinue
        foreach ($key in $keys) {
            $props = Get-ItemProperty -LiteralPath $key.PSPath -ErrorAction SilentlyContinue
            if ($null -eq $props -or $props.DisplayName -notlike 'Inno Setup*') {
                continue
            }
            $location = [string]$props.InstallLocation
            if ([string]::IsNullOrWhiteSpace($location)) { continue }
            $candidate = Join-Path $location 'ISCC.exe'
            if (Test-Path -LiteralPath $candidate) {
                return $candidate
            }
        }
    }
    foreach ($folder in @('ProgramFiles', 'ProgramFilesX86')) {
        $base = [Environment]::GetFolderPath($folder)
        if ([string]::IsNullOrWhiteSpace($base)) { continue }
        foreach ($version in @('Inno Setup 7', 'Inno Setup 6')) {
            $candidate = Join-Path $base (Join-Path $version 'ISCC.exe')
            if (Test-Path -LiteralPath $candidate) {
                return $candidate
            }
        }
    }
    $localBase = [Environment]::GetFolderPath('LocalApplicationData')
    if (-not [string]::IsNullOrWhiteSpace($localBase)) {
        foreach ($version in @('Inno Setup 7', 'Inno Setup 6')) {
            $candidate = Join-Path $localBase (Join-Path 'Programs' (Join-Path $version 'ISCC.exe'))
            if (Test-Path -LiteralPath $candidate) {
                return $candidate
            }
        }
    }
    return ''
}

# ------------------------------------------------------------
# rollback state
# ------------------------------------------------------------
$Prepared = @()
$Published = $false
function Invoke-Rollback {
    if ($Published -or -not $Prepared.Count) { return }
    Write-Warn 'Rolling back changed outputs...'
    foreach ($pair in $Prepared) {
        Remove-Quiet $pair.Live
        if ($pair.Saved) {
            try {
                [IO.Directory]::Move($pair.Old, $pair.Live)
                Write-Warn "Restored: $($pair.Live)"
            } catch {
                Write-Warn "Could not restore $($pair.Live). Backup: $($pair.Old)"
            }
        }
    }
}

# ------------------------------------------------------------
# main
# ------------------------------------------------------------
Write-Host ''
Write-Host '============================================================'
Write-Host ' dlqq-llm-webui - build release package'
Write-Host '============================================================'
Write-Host ''

try {
    Write-Step 'Checking runtime, dependency closure and distribution notices...'
    & $PyExe -I -B -X utf8 $Bundle --verify
    if ($LASTEXITCODE -ne 0) { throw 'Runtime audit failed. Run make_runtime_env.ps1 first.' }
    & $PyExe -I -B -X utf8 $Audit $ProjectDir
    if ($LASTEXITCODE -ne 0) { throw 'Review the component notices before packaging.' }
    & $PyExe -I -B -X utf8 $WorkflowChecks $ProjectDir
    if ($LASTEXITCODE -ne 0) { throw 'Offline workflow checks failed.' }
    if ($AuditOnly) {
        Write-Ok 'Preflight checks passed. No release files were changed.'
        exit 0
    }

    # ---- 0. read version ----------------------------------
    if (-not (Test-Path -LiteralPath $VersionFile)) {
        throw "Version config not found: $VersionFile"
    }
    $versionData = Get-Content -LiteralPath $VersionFile -Raw | ConvertFrom-Json
    $ProjectName = [string]$versionData.project_name
    $Version = [string]$versionData.version
    if ([string]::IsNullOrWhiteSpace($ProjectName) -or
        [string]::IsNullOrWhiteSpace($Version)) {
        throw "project_name / version missing in: $VersionFile"
    }
    $ProjectName = $ProjectName.Trim()
    $Version = $Version.Trim()
    $Package = "$ProjectName-$Version"
    if ($Package -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._-]*$') {
        throw "Invalid release directory name: $Package"
    }
    $InnoVersion = Get-NumericVersion $Version

    if ([string]::IsNullOrWhiteSpace($BuildScript)) {
        $BuildScript = Join-Path $ProjectDir 'script\compile_start\compile_start_exe.bat'
    }

    Write-Step "Project  : $ProjectName"
    Write-Step "Version  : $Version"
    Write-Step "Package  : $Package"

    # ---- 1. build launcher --------------------------------
    if ($SkipBuild) {
        Write-Warn 'Skipping the launcher build (-SkipBuild).'
    } else {
        if (-not (Test-Path -LiteralPath $BuildScript)) {
            throw "Launcher build script not found: $BuildScript"
        }
        Write-Step "Building the launcher: $BuildScript -ai"
        & $BuildScript -ai
        if ($LASTEXITCODE -ne 0) {
            throw "Launcher build failed with exit code $LASTEXITCODE."
        }
    }

    # ---- 2. validate inputs -------------------------------
    $JavaHome  = Join-Path $RuntimeDir 'java'
    $JlinkExe  = Join-Path $JavaHome 'bin\jlink.exe'
    $JavacExe  = Join-Path $JavaHome 'bin\javac.exe'
    $HttpProvider = Join-Path $ProjectDir 'code\tools\DlqqLoopbackProvider.java'
    $JmodsDir  = Join-Path $JavaHome 'jmods'
    $JarFile   = Join-Path $RuntimeDir 'dlqq_mcp_server.jar'
    $McpLicense = Join-Path $RuntimeDir 'LICENSE'
    $McpNotices = Join-Path $RuntimeDir 'THIRD-PARTY-NOTICES.txt'
    $McpLicenses = Join-Path $RuntimeDir 'licenses'
    $PyRuntime = Join-Path $RuntimeDir 'python'
    $LibsDir   = Join-Path $RuntimeDir 'libs'
    $ProjectLicense = Join-Path $ProjectDir 'LICENSE'
    $Notices = Join-Path $ProjectDir 'THIRD-PARTY-NOTICES.txt'
    $BundledLibsNotice = Join-Path $ProjectDir 'licenses\PYTHON-BUNDLED-LIBS.txt'
    $DemoModelDir = Join-Path $ProjectDir 'model\chat_demo'
    $DemoResDir = Join-Path $ProjectDir 'res\chat_demo'

    $required = @(
        @{ Path = $StartExe;       Name = '.runtime\start.exe (run compile_start first)' },
        @{ Path = $IconFile;       Name = 'script\compile_start\logo.ico' },
        @{ Path = $IconPng;        Name = 'script\compile_start\logo.png' },
        @{ Path = $JlinkExe;       Name = 'Java jlink.exe' },
        @{ Path = $JavacExe;       Name = 'Java javac.exe' },
        @{ Path = $HttpProvider;   Name = 'MCP loopback provider source' },
        @{ Path = $JmodsDir;       Name = 'Java jmods' },
        @{ Path = $JarFile;        Name = 'dlqq_mcp_server.jar' },
        @{ Path = $McpLicense;     Name = '.runtime\LICENSE (MCP server license)' },
        @{ Path = $McpNotices;     Name = '.runtime\THIRD-PARTY-NOTICES.txt (MCP server notices)' },
        @{ Path = $McpLicenses;    Name = '.runtime\licenses (MCP library licenses)' },
        @{ Path = (Join-Path $PyRuntime 'python.exe'); Name = 'Python runtime' },
        @{ Path = $LibsDir;        Name = 'MCP dependency jars' },
        @{ Path = $ProjectLicense; Name = 'LICENSE' },
        @{ Path = $Notices;        Name = 'THIRD-PARTY-NOTICES.txt' },
        @{ Path = $BundledLibsNotice; Name = 'licenses\PYTHON-BUNDLED-LIBS.txt' },
        @{ Path = $DemoModelDir;   Name = 'model\chat_demo' },
        @{ Path = $DemoResDir;     Name = 'res\chat_demo' }
    )
    foreach ($item in $required) {
        if (-not (Test-Path -LiteralPath $item.Path)) {
            throw "Missing $($item.Name): $($item.Path)"
        }
    }
    Write-Ok 'All required inputs are present.'

    # ---- 3. prepare release directories -------------------
    $ReleaseDir = Join-Path $ReleaseBase $Package
    $NewBin = Join-Path $ReleaseDir 'bin'
    $NewZip = Join-Path $ReleaseDir 'zip'
    $NewExe = Join-Path $ReleaseDir 'exe'
    $Stamp = (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-' + $PID
    foreach ($dir in @($ReleaseBase, $ReleaseDir)) {
        Ensure-Dir $dir
        if ((Get-Item -LiteralPath $dir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to build through a directory link: $dir"
        }
    }
    $targets = @($NewBin)
    if (-not $SkipZip) { $targets += $NewZip }
    if (-not $SkipInstaller) { $targets += $NewExe }
    foreach ($live in $targets) {
        $old = "$live.old-$Stamp"
        if ((Split-Path -Parent ([IO.Path]::GetFullPath($live))) -ne $ReleaseDir -or
                (Test-Path -LiteralPath $old)) { throw "Unexpected release target: $live" }
        $saved = Test-Path -LiteralPath $live
        if ($saved) {
            if ((Get-Item -LiteralPath $live -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Refusing to replace a directory link: $live"
            }
            [IO.Directory]::Move($live, $old)
        }
        $Prepared += @{ Live = $live; Old = $old; Saved = $saved }
        Ensure-Dir $live
    }
    Write-Ok 'Prepared requested release directories.'

    # ---- 4. minimal JRE -----------------------------------
    $BinRuntime = Join-Path $NewBin '.runtime'
    Ensure-Dir $BinRuntime
    $BinJava = Join-Path $BinRuntime 'java'
    Write-Step "Generating the minimal JRE with jlink -> $BinJava"
    $jlinkArgs = @(
        '--module-path', $JmodsDir,
        '--add-modules', ($JreModules -join ','),
        '--output', $BinJava,
        '--strip-debug',
        '--no-man-pages',
        '--no-header-files',
        '--compress=zip-6'
    )
    & $JlinkExe @jlinkArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Warn 'jlink failed with compression, retrying without it...'
        Remove-Quiet $BinJava
        $jlinkArgs = @(
            '--module-path', $JmodsDir,
            '--add-modules', ($JreModules -join ','),
            '--output', $BinJava,
            '--strip-debug',
            '--no-man-pages',
            '--no-header-files'
        )
        & $JlinkExe @jlinkArgs
        if ($LASTEXITCODE -ne 0) {
            throw 'jlink failed. See the output above.'
        }
    }
    $jreStats = Get-DirStats $BinJava
    Write-Ok ("JRE built: {0} files, {1} MB." -f $jreStats.Count, $jreStats.MB)

    # ---- 5. Java license material -------------------------
    $SrcLegal = Join-Path $JavaHome 'legal'
    if (Test-Path -LiteralPath $SrcLegal) {
        Copy-Tree $SrcLegal (Join-Path $BinJava 'legal')
        Write-Ok 'Copied Java legal\.'
    } else {
        throw "Missing the Java legal directory: $SrcLegal"
    }
    Copy-OneFile (Join-Path $SrcLegal 'java.base\LICENSE') (Join-Path $BinJava 'LICENSE')

    # ---- 6. minimal Python runtime ------------------------
    $BinPython = Join-Path $BinRuntime 'python'
    Write-Step "Copying the Python runtime -> $BinPython"
    Copy-Tree $PyRuntime $BinPython $PythonExcludeDirs $PythonExcludePatterns

    # ---- 7. import only runtime distributions, including shared namespaces ----
    & $PyExe -I -B -X utf8 $Bundle --release $BinPython
    if ($LASTEXITCODE -ne 0) { throw 'Runtime dependency copy failed.' }
    $BinPyExe = Join-Path $BinPython 'python.exe'
    & $BinPyExe -I -B -X utf8 -m pip --isolated check
    if ($LASTEXITCODE -ne 0) { throw 'The release has missing or conflicting dependencies.' }
    & $BinPyExe -I -B -X utf8 $Bundle --verify --strict
    if ($LASTEXITCODE -ne 0) { throw 'The release failed its isolated runtime and notice checks.' }
    $pyStats = Get-DirStats $BinPython
    Write-Ok ("Python copied: {0} files, {1} MB." -f $pyStats.Count, $pyStats.MB)

    # ---- 8. dependency jars --------------------------------
    $BinLibs = Join-Path $BinRuntime 'libs'
    Write-Step "Copying the dependency jars -> $BinLibs"
    Copy-Tree $LibsDir $BinLibs
    # The release runs a trimmed JRE. Compile the WebUI-owned listener here.
    $HttpClasses = Join-Path $BinRuntime 'mcp-http'
    Ensure-Dir $HttpClasses
    & $JavacExe --add-exports 'jdk.httpserver/sun.net.httpserver=ALL-UNNAMED' -encoding UTF-8 -proc:none -d $HttpClasses $HttpProvider
    if ($LASTEXITCODE -ne 0) { throw 'Failed to compile the MCP loopback provider.' }
    $libStats = Get-DirStats $BinLibs
    Write-Ok ("Copied {0} jars ({1} MB)." -f $libStats.Count, $libStats.MB)

    # ---- 9. keep each application's license set beside its notices ----
    Copy-Tree (Join-Path $ProjectDir 'licenses') (Join-Path $NewBin 'licenses')
    Copy-Tree $McpLicenses (Join-Path $BinRuntime 'licenses')
    Write-Ok 'Copied WebUI licenses and MCP server licenses separately.'

    # ---- 10. jar, launcher, application files -------------
    Write-Step 'Copying launcher, MCP jar and application files...'
    [IO.File]::Copy($StartExe, (Join-Path $NewBin 'start.exe'), $true)
    [IO.File]::Copy($JarFile, (Join-Path $BinRuntime 'dlqq_mcp_server.jar'), $true)
    [IO.File]::Copy($McpLicense, (Join-Path $BinRuntime 'LICENSE'), $true)
    [IO.File]::Copy($McpNotices, (Join-Path $BinRuntime 'THIRD-PARTY-NOTICES.txt'), $true)
    [IO.File]::Copy($IconFile, (Join-Path $BinRuntime 'logo.ico'), $true)
    [IO.File]::Copy($IconPng, (Join-Path $BinRuntime 'logo.png'), $true)

    Ensure-Dir (Join-Path $BinRuntime 'default_workspace')
    Copy-Tree (Join-Path $ProjectDir 'code') (Join-Path $NewBin 'code') @('__pycache__') @('*.pyc', '*.pyo')
    Copy-Tree (Join-Path $ProjectDir 'web') (Join-Path $NewBin 'web') @('__pycache__') @('*.pyc', '*.pyo')
    Copy-Tree (Join-Path $ProjectDir 'properties') (Join-Path $NewBin 'properties')
    # Ship the built-in chat_demo corpus and trained model so a fresh install
    # can run the demo without downloading corpus or weights.
    Copy-Tree $DemoModelDir (Join-Path $NewBin 'model\chat_demo')
    Copy-Tree $DemoResDir (Join-Path $NewBin 'res\chat_demo')

    # README files are repository documentation, not part of the installed
    # product; the release intentionally does not ship them.
    [IO.File]::Copy($ProjectLicense, (Join-Path $NewBin 'LICENSE'), $true)
    [IO.File]::Copy($Notices, (Join-Path $NewBin 'THIRD-PARTY-NOTICES.txt'), $true)
    & $BinPyExe -I -B -X utf8 $Audit $NewBin --release
    if ($LASTEXITCODE -ne 0) { throw 'Release notices are incomplete.' }
    & $BinPyExe -I -B -X utf8 $WorkflowChecks $NewBin
    if ($LASTEXITCODE -ne 0) { throw 'Offline workflow checks failed in the packaged interpreter.' }
    Write-Ok 'Verified application files, workflows and third-party notices.'

    $binStats = Get-DirStats $NewBin
    Write-Host ''
    Write-Ok ("Payload ready: {0} files, {1} MB." -f $binStats.Count, $binStats.MB)

    # ---- 11. compressed archive ---------------------------
    $XzPath = Join-Path $NewZip "$Package-win-x86_64-bin.tar.xz"
    $ZipPath = Join-Path $NewZip "$Package-win-x86_64-bin.zip"
    if ($SkipZip) {
        Write-Warn 'Skipping the archive (-SkipZip).'
    } else {
        $TarExe = (Get-Command tar.exe -ErrorAction SilentlyContinue)
        if ($TarExe) {
            Write-Step "Creating the tar.xz archive -> $XzPath"
            if (Test-Path -LiteralPath $XzPath) { Remove-Item -LiteralPath $XzPath -Force }
            $StagePath = Join-Path $ReleaseDir $Package
            $renamed = $false
            try {
                [IO.Directory]::Move($NewBin, $StagePath)
                $renamed = $true
                & $TarExe.Source -cJf $XzPath -C $ReleaseDir $Package
                if ($LASTEXITCODE -ne 0) {
                    throw "tar failed with exit code $LASTEXITCODE."
                }
            } finally {
                if ($renamed -and (Test-Path -LiteralPath $StagePath)) {
                    [IO.Directory]::Move($StagePath, $NewBin)
                }
            }
            if (-not (Test-Path -LiteralPath $XzPath)) {
                throw "The archive was not produced: $XzPath"
            }
            $xzSize = [math]::Round((Get-Item -LiteralPath $XzPath).Length / 1MB, 1)
            Write-Ok "tar.xz created: $xzSize MB"
        } else {
            Write-Warn 'tar.exe is unavailable, falling back to zip.'
            Write-Step "Creating the zip -> $ZipPath"
            if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
            $binRootLength = (Resolve-Path -LiteralPath $NewBin).Path.Length + 1
            $archive = [IO.Compression.ZipFile]::Open($ZipPath, 'Create')
            try {
                Get-ChildItem -LiteralPath $NewBin -Recurse -File | ForEach-Object {
                    $relative = $_.FullName.Substring($binRootLength) -replace '\\', '/'
                    $entryName = "$Package/$relative"
                    [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                        $archive, $_.FullName, $entryName,
                        [IO.Compression.CompressionLevel]::Optimal)
                }
            } finally {
                $archive.Dispose()
            }
            $zipSize = [math]::Round((Get-Item -LiteralPath $ZipPath).Length / 1MB, 1)
            Write-Ok "Zip created: $zipSize MB"
        }
    }

    # ---- 12. installer ------------------------------------
    $InstallerPath = Join-Path $NewExe "$Package-win-x86_64-installer.exe"
    if ($SkipInstaller) {
        Write-Warn 'Skipping the installer (-SkipInstaller).'
    } else {
        $Iscc = Find-IsccCompiler $Iscc
        if ([string]::IsNullOrWhiteSpace($Iscc)) {
            throw 'Inno Setup compiler not found (PATH, uninstall registry, Program Files). Pass -Iscc <path>.'
        }
        if (-not (Test-Path -LiteralPath $Iscc)) {
            throw "Inno Setup compiler not found: $Iscc"
        }
        if (-not (Test-Path -LiteralPath $IconFile)) {
            throw "Icon file not found: $IconFile"
        }
        $LangDir = Join-Path (Split-Path -Parent $Iscc) 'Languages'
        $LangFile = Join-Path $LangDir 'ChineseSimplified.isl'
        if (-not (Test-Path -LiteralPath $LangFile)) {
            throw "Inno Setup language file not found: $LangFile"
        }

        Write-Step 'Generating the Inno Setup script...'
        $IssTemplate = Join-Path $ScriptDir 'installer.iss.template'
        if (-not (Test-Path -LiteralPath $IssTemplate)) {
            throw "Installer template not found: $IssTemplate"
        }
        Ensure-Dir $IssDir
        $IssPath = Join-Path $IssDir "$Package-installer.iss"
        $DefaultInstallDir = "D:\Soft\dlqq\dlw\$Version"
        $issText = [IO.File]::ReadAllText($IssTemplate, [Text.UTF8Encoding]::new($false))
        $issText = $issText.Replace('@@VERSION@@', $Version)
        $issText = $issText.Replace('@@FILEVERSION@@', $InnoVersion)
        $issText = $issText.Replace('@@SRCDIR@@', $NewBin)
        $issText = $issText.Replace('@@OUTDIR@@', $NewExe)
        $issText = $issText.Replace('@@OUTBASE@@', "$Package-win-x86_64-installer")
        $issText = $issText.Replace('@@ICONFILE@@', $IconFile)
        $issText = $issText.Replace('@@LANGDIR@@', $LangDir)
        $issText = $issText.Replace('@@DEFAULTDIR@@', $DefaultInstallDir)
        $issText = "; Generated from installer.iss.template by make_release_env.ps1.`r`n" +
                   "; Edit the template, not this file.`r`n" +
                   $issText
        Write-TextFileBom $IssPath $issText
        Write-Ok "Inno Setup script: $IssPath"

        Write-Step 'Compiling the installer...'
        & $Iscc "/Q" $IssPath
        if ($LASTEXITCODE -ne 0) {
            throw "ISCC failed with exit code $LASTEXITCODE."
        }
        if (-not (Test-Path -LiteralPath $InstallerPath)) {
            throw "The installer was not produced: $InstallerPath"
        }
        $installerSize = [math]::Round((Get-Item -LiteralPath $InstallerPath).Length / 1MB, 1)
        Write-Ok "Installer created: $installerSize MB"
    }

    # ---- 13. finalize ------------------------------------
    Write-Step 'Finalizing the package...'
    $Published = $true
    foreach ($pair in $Prepared) {
        if ($pair.Saved) { Remove-Quiet $pair.Old }
    }

    Write-Host ''
    Write-Host '============================================================'
    Write-Host ' Done.'
    Write-Host '============================================================'
    Write-Host " Release   : $ReleaseDir"
    Write-Host " Payload   : $NewBin ($($binStats.Count) files, $($binStats.MB) MB)"
    if (-not $SkipZip) {
        if (Test-Path -LiteralPath $XzPath) {
            Write-Host " Archive   : $XzPath"
        } else {
            Write-Host " Archive   : $ZipPath"
        }
    }
    if (-not $SkipInstaller) { Write-Host " Installer : $InstallerPath" }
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
