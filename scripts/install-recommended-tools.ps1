$ErrorActionPreference = "Stop"
Write-Host "Installing safe recommended global developer tools..." -ForegroundColor Cyan

# shabi-security: ignore SEC-UNPINNED-INSTALL reason=legacy-recommended-tool-install-pin-pending owner=platform-maintainers expires=2027-02-28
npm install -g @playwright/cli@latest
playwright-cli install-browser
playwright-cli install --skills
npm install -g skillui

Write-Host "Context7 setup is interactive. Run separately:" -ForegroundColor Yellow
# shabi-security: ignore SEC-UNPINNED-NPX-PKG reason=interactive-context7-setup-pin-pending owner=platform-maintainers expires=2027-02-28
Write-Host "  npx ctx7 setup --codex"
Write-Host "Strix is intentionally NOT auto-installed. Follow its official WSL/Docker setup and authorized-target policy." -ForegroundColor Yellow
