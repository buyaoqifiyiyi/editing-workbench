<#
.SYNOPSIS
    One-command fresh-PC setup for OpenEdit Engine (Python deps, external tools, and offline AI weights).
.EXAMPLE
    .\scripts\setup.ps1 -Tier ai -Gpu -HfMirror -SyncSkill
.EXAMPLE
    .\scripts\setup.ps1 -Tier full -InstallCopy -Gpu -HfMirror -SyncSkill -WithAceStep
#>
[CmdletBinding()]
param(
    [ValidateSet('core', 'ai', 'full', 'gpu-heavy')]
    [string]$Tier = 'ai',
    [switch]$PluginOnly,
    [switch]$Gpu,
    [switch]$HfMirror,
    [switch]$WithAceStep,
    [switch]$DryRun,
    [switch]$SyncSkill,
    [switch]$InstallPlugin,
    [switch]$InstallCopy,
    [string]$PluginsDir = (Join-Path $env:USERPROFILE '.gemini\config\plugins'),
    [string]$VenvDir = (Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv'),
    [string]$ToolsDir = (Join-Path $env:LOCALAPPDATA 'OpenEditTools'),
    [string]$EngineDir = (Join-Path $env:LOCALAPPDATA 'OpenEditEngine')
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

function Find-Python312 {
    $candidates = @('py.exe', (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'), 'python.exe')
    foreach ($name in $candidates) {
        $cmd = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $cmd -or $cmd.Source -like '*\Microsoft\WindowsApps\python.exe') { continue }
        $selector = @()
        if ($name -eq 'py.exe') { $selector = @('-3.12') }
        try {
            $exe = & $cmd.Source @selector -I -c "import sys; print(sys.executable) if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else sys.exit(1)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe }
        } catch { continue }
    }
}

function Install-Prerequisite([string]$PackageId) {
    if ($DryRun) { Write-Host "[DryRun] Would install $PackageId with WinGet"; return }
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw "Install or update Microsoft App Installer to enable WinGet, then rerun setup (missing $PackageId)."
    }
    & winget.exe install --id $PackageId --exact --source winget --scope user --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "WinGet could not install $PackageId (exit $LASTEXITCODE)." }
    $env:Path = (@($env:Path, [Environment]::GetEnvironmentVariable('Path','User'), [Environment]::GetEnvironmentVariable('Path','Machine')) | Where-Object { $_ }) -join ';'
}

$venvPy = Join-Path $VenvDir 'Scripts\python.exe'
if ($PluginOnly) { $InstallPlugin = $true }
$extras = if ($PluginOnly) { '.[mcp]' } elseif ($Gpu) { '.[all,gpu]' } elseif ($Tier -eq 'core') { '.[mcp]' } else { '.[all]' }

Write-Host "[OpenEdit Setup] Repo: $RepoRoot | Mode: $(if ($PluginOnly) { 'plugin-only' } else { $Tier }) | Venv: $VenvDir | Tools: $ToolsDir"

if (-not (Test-Path -LiteralPath $venvPy)) {
    $basePy = Find-Python312
    if (-not $basePy) {
        Install-Prerequisite 'Python.Python.3.12'
        if (-not $DryRun) {
            $basePy = Find-Python312
            if (-not $basePy) { throw '64-bit Python 3.12 could not be located after installation.' }
        }
    }
    if ($DryRun) {
        Write-Host "[DryRun] Would create Python 3.12 venv at $VenvDir"
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path $VenvDir -Parent) | Out-Null
        & $basePy -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
}

if (-not $PluginOnly) {
    foreach ($toolName in @('ffmpeg', 'ffprobe')) {
        $override = [Environment]::GetEnvironmentVariable("OPENEDIT_$($toolName.ToUpperInvariant())")
        if ($override -and (Test-Path -LiteralPath ([Environment]::ExpandEnvironmentVariables($override)) -PathType Leaf)) { continue }
        if (-not (Get-Command "$toolName.exe" -CommandType Application -ErrorAction SilentlyContinue)) {
            Install-Prerequisite 'Gyan.FFmpeg'
            break
        }
    }
}

$installMode = if ($InstallCopy) { 'copy' } else { 'editable' }
if ($PluginOnly) {
    if ($DryRun) {
        $pipFlags = if ($InstallCopy) { '' } else { '-e ' }
        Write-Host "[DryRun] Would install plugin-only package: `"$venvPy`" -m pip install $pipFlags$extras"
    } else {
        & $venvPy -I -m pip install --upgrade pip
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $pipFlag = if ($InstallCopy) { '--upgrade' } else { '-e' }
        Push-Location $RepoRoot
        try {
            & $venvPy -I -m pip install $pipFlag $extras
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            Pop-Location
        }
    }
} else {
    $bootArgs = @('--tier', $Tier, '--tools-dir', $ToolsDir, '--engine-dir', $EngineDir)
    if ($HfMirror) { $bootArgs += @('--hf-endpoint', 'https://hf-mirror.com') }
    if ($DryRun) {
        $pipFlags = if ($InstallCopy) { '' } else { '-e ' }
        Write-Host "[DryRun] Would install package: `"$venvPy`" -m pip install $pipFlags$extras"
        $bootArgs += '--dry-run'
    }

    $bootstrapPy = if (Test-Path -LiteralPath $venvPy) { $venvPy } else { $basePy }
    if ($bootstrapPy) {
        $bootstrapEntry = @'
import importlib.util
from pathlib import Path
import subprocess
import sys

src = Path(sys.argv[1])
extras, mode = sys.argv[2:4]
args = sys.argv[4:]
sys.path[:0] = [str(src / 'openedit_engine/runtime/scripts'), str(src)]
import bootstrap_tools

def install_engine():
    pip = [sys.executable, '-I', '-m', 'pip', 'install']
    subprocess.run([*pip, '--upgrade', 'pip'], cwd=src.parent)
    editable = ['-e'] if mode == 'editable' else ['--upgrade']
    subprocess.run([*pip, *editable, extras], cwd=src.parent, check=True)

before_switch = None
if '--dry-run' not in args:
    # A fresh venv needs Pillow before Craft extraction can load its helpers.
    # Existing installs can finish tool preparation before replacing the engine.
    if importlib.util.find_spec('PIL') is None:
        install_engine()
    else:
        before_switch = install_engine
sys.exit(bootstrap_tools.main(args, _before_switch=before_switch))
'@
        & $bootstrapPy -I -B -c $bootstrapEntry (Join-Path $RepoRoot 'src') $extras $installMode @bootArgs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        Write-Host "[DryRun] Would run bootstrap: openedit bootstrap $($bootArgs -join ' ')"
    }

    if ($WithAceStep -and $Tier -ne 'gpu-heavy') {
        $aceArgs = @('--only', 'acestep', '--tools-dir', $ToolsDir, '--engine-dir', $EngineDir)
        if ($HfMirror) { $aceArgs += @('--hf-endpoint', 'https://hf-mirror.com') }
        if ($DryRun) { $aceArgs += '--dry-run' }
        if ($bootstrapPy) {
            $aceEntry = @'
from pathlib import Path
import sys
src = Path(sys.argv[1])
sys.path[:0] = [str(src / 'openedit_engine/runtime/scripts'), str(src)]
import bootstrap_tools
sys.exit(bootstrap_tools.main(sys.argv[2:]))
'@
            & $bootstrapPy -I -B -c $aceEntry (Join-Path $RepoRoot 'src') @aceArgs
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } else {
            Write-Host "[DryRun] Would run bootstrap: openedit bootstrap $($aceArgs -join ' ')"
        }
    }

    if (-not $DryRun) {
        Write-Host '[OpenEdit Setup] Running openedit doctor...'
        $previousToolsDir = $env:OPENEDIT_CRAFT_TOOLS_DIR
        try {
            $env:OPENEDIT_CRAFT_TOOLS_DIR = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath(
                [Environment]::ExpandEnvironmentVariables($ToolsDir))
            $report = & $venvPy -I -m openedit_engine doctor
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            $env:OPENEDIT_CRAFT_TOOLS_DIR = $previousToolsDir
        }
        $report | Write-Output
        if (($report -join [Environment]::NewLine | ConvertFrom-Json).status -ne 'ready') {
            throw 'OpenEdit core is not ready. See the doctor report above.'
        }
    }
}

if ($SyncSkill) {
    $srcSkill = Join-Path $RepoRoot 'adapters\skills\editing-workbench'
    $dstRoots = @((Join-Path $env:USERPROFILE '.agents\skills\editing-workbench'))
    $geminiSkillsParent = Join-Path $env:USERPROFILE '.gemini\config\skills'
    if (Test-Path $geminiSkillsParent -PathType Container) {
        $dstRoots += (Join-Path $geminiSkillsParent 'editing-workbench')
    }
    foreach ($dstSkill in $dstRoots) {
        if ($DryRun) {
            Write-Host "[DryRun] Would copy Skill template '$srcSkill' -> '$dstSkill'"
        } else {
            New-Item -ItemType Directory -Force -Path $dstSkill | Out-Null
            foreach ($sub in @('SKILL.md', 'agents', 'modules')) {
                $s = Join-Path $srcSkill $sub
                $d = Join-Path $dstSkill $sub
                if (Test-Path $s -PathType Container) {
                    if (Test-Path $d) { Remove-Item $d -Recurse -Force }
                    Copy-Item $s $d -Recurse -Force
                } else {
                    Copy-Item $s $d -Force
                }
            }
            Write-Host "[OpenEdit Setup] Synced Skill template to $dstSkill"
        }
    }
}

if ($InstallPlugin) {
    if ($DryRun) {
        Write-Host "[DryRun] Would install Antigravity core plugin to $PluginsDir\editing-workbench"
    } else {
        $plugReport = & $venvPy -I -m openedit_engine extensions install-core-plugin --plugins-dir $PluginsDir --python $venvPy --tools-dir $ToolsDir --engine-dir $EngineDir
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $plugReport | Write-Output
    }
}

if ($PluginOnly -and -not $DryRun) {
    Write-Host '[OpenEdit Setup] 工作台插件本体已安装！请重启或打开 Antigravity -> 左侧边栏「视频工作台」，面板会自动检测本机配置并推荐组合，点击「一键采用推荐组合」即可自动下载安装。'
}
