$ErrorActionPreference = "Stop"
Write-Host "Bootstrapping Shabi Agent Platform..." -ForegroundColor Cyan
if (-not (Test-Path ".venv")) { py -m venv .venv }
& .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest
shabi doctor
Write-Host "Bootstrap complete." -ForegroundColor Green
