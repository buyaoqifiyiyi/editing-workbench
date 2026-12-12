# One-line Windows installer for OpenEdit Video Workbench (core only)
param(
    [string]$Repo = "buyaoqifiyiyi/editing-workbench",
    [string]$Ref = "main"
)

$ErrorActionPreference = "Stop"
$zipUrl = "https://github.com/$Repo/archive/refs/heads/$Ref.zip"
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
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $setupScript -Tier core -InstallCopy -InstallPlugin
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host ""
    Write-Host "[OpenEdit] 安装完成！请重启或打开 Antigravity -> 左侧边栏「视频工作台」按需安装扩展。"
} finally {
    if (Test-Path $tmpRoot) {
        Remove-Item $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
