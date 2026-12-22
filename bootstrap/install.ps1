# One-line Windows installer for OpenEdit Video Workbench (plugin-only by default; pass -Tier for full local install)
param(
    [string]$Repo = "buyaoqifiyiyi/editing-workbench",
    [string]$Ref = "main",
    [string]$Tier = ""
)

$ErrorActionPreference = "Stop"
$refKind = if ($Ref -cmatch '^v[0-9]+\.[0-9]+\.[0-9]+$') { 'tags' } else { 'heads' }
$zipUrl = "https://github.com/$Repo/archive/refs/$refKind/$Ref.zip"
$tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("openedit-bootstrap-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null

try {
    $zipPath = Join-Path $tmpRoot "workbench.zip"
    Write-Host "[OpenEdit] Downloading $zipUrl ..."
    Invoke-WebRequest -Uri $zipUrl -OutFile $zipPath -UseBasicParsing
    Expand-Archive -Path $zipPath -DestinationPath $tmpRoot -Force
    $repoDir = Get-ChildItem -Path $tmpRoot -Directory | Select-Object -First 1
    if (-not $repoDir) { throw "Failed to locate extracted repository directory." }
    $setupScript = Join-Path $repoDir.FullName "scripts\setup.ps1"
    $setupArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $setupScript)
    if ($Tier) {
        $setupArgs += @('-Tier', $Tier)
    } else {
        $setupArgs += @('-PluginOnly')
    }
    $setupArgs += @('-InstallCopy', '-InstallPlugin')
    if (-not (Test-Path (Join-Path $env:USERPROFILE '.agents\skills\editing-workbench'))) {
        $setupArgs += '-SyncSkill'
    }
    & powershell.exe @setupArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host ""
    Write-Host "[OpenEdit] 工作台插件本体安装完成！请打开 Antigravity -> 左侧边栏「视频工作台」，面板将自动检测电脑配置并引导一键下载推荐组合（或按需连接 Colab / Flow）。"
} finally {
    if (Test-Path $tmpRoot) {
        Remove-Item $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
