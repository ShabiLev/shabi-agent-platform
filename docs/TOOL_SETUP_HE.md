<div dir="rtl">

# Tool Setup

הפלטפורמה מזהה כלים באמצעות `shabi doctor` ולא מתקינה Security/Infrastructure tools אוטומטית.

## Playwright CLI
```powershell
# shabi-security: ignore SEC-UNPINNED-INSTALL reason=legacy-recommended-tool-install-pin-pending owner=platform-maintainers expires=2027-02-28
npm install -g @playwright/cli@latest
playwright-cli install-browser
playwright-cli install --skills
```

## Context7
```powershell
# shabi-security: ignore SEC-UNPINNED-NPX-PKG reason=interactive-context7-setup-pin-pending owner=platform-maintainers expires=2027-02-28
npx ctx7 setup --codex
```

## SkillUI
```powershell
npm install -g skillui
```

## Strix
מומלץ Windows + WSL2 + Docker. יש להתקין לפי התיעוד הרשמי ולהפעיל רק על targets מורשים.

## GitHub
```powershell
git --version
gh --version
```

</div>
