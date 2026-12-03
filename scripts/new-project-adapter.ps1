param([Parameter(Mandatory=$true)][string]$ProjectPath)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root "templates\project.yaml"
$targetDir = Join-Path $ProjectPath ".shabi"
$target = Join-Path $targetDir "project.yaml"
New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
if (Test-Path $target) { throw "Adapter already exists: $target" }
Copy-Item $source $target
Write-Host "Created: $target" -ForegroundColor Green
