# Public repository protection settings (free capabilities only) — applied 2026-12-03

Public repository: `ShabiLev/shabi-agent-platform` (clean history, one initial commit). It was created from a verified export of a separate canonical source repository, which is not public; this document describes the settings now applied to the public repository.

## What was verified (official GitHub docs read 2026-12-01; page dates not shown)
- GitHub Free: "unlimited collaborators on unlimited public repositories with a full feature set"; Dependabot alerts and GitHub Pages for public repositories are listed; GitHub-hosted Actions are free for public repositories.
- Pages limits: published site ≤ 1 GB, deployment timeout 10 min, soft 100 GB/month bandwidth, soft 10 builds/hour (not applied to a custom Actions workflow); not for commercial/SaaS hosting. A static landing page is within these.
- **NOT confirmed from the docs read:** rulesets and bypass actors on Free public repositories (the rulesets page names Team/Enterprise in one sentence and does not exclude Free public repos); secret scanning/push protection, code scanning, private vulnerability reporting, Discussions, CODEOWNERS (not stated on the pages read). **Procedure:** after the public repo exists, read-only `gh api repos/<repo>/rulesets` and Settings screens decide; if rulesets are refused, use classic branch protection with the same checks. Do not claim a protection until `shabi branch-protection` or the audit shows it.

## Trust model for a solo maintainer (no pretend second reviewer)
- One maintainer. Merges go through pull requests with required status checks (7 checks, from `quality.yml` job names) and linear history; **0 required approvals**, because GitHub does not let an author approve their own PR and 1 approval would lock the maintainer out.
- Admin role is a bypass actor in `pull_request` mode only (cannot push directly, can merge); this avoids unrecoverable lockout. Direct pushes, force pushes and branch deletion are blocked; release tags `v*` cannot be moved or deleted.
- `required_signatures` is deliberately not required (lockout risk until signing is set up on every machine).
- Honest limit: the maintainer can still merge their own change once CI is green. Independent review is a process commitment, not a technical control, until a second maintainer exists.
- Fork PRs: no secrets, read-only token, no `pull_request_target` workflow; first-time contributor workflows need maintainer approval (Settings > Actions > General).

## Settings applied (each reversible)
1. Create repo (public, no template, clean history from the verified export), default branch `main`.
2. Actions: allow actions; require full-SHA pinning (all current actions are pinned; `tests/test_round15_workflow_pins.py`); default token read-only; "approve PRs" off.
3. Rulesets from this folder, first with `enforcement: evaluate`, then `active` after one green PR: `docs/github/main-ruleset.json` and `docs/github/tags-ruleset.json`.
4. Security: enable Dependabot alerts (+ security updates), private vulnerability reporting, secret scanning + push protection if offered; Discussions with categories Announcements, Q&A, Ideas, Show and tell.
5. Pages: Settings > Pages > Source "GitHub Actions"; the workflow is `.github/workflows/pages.yml`. No custom domain, no analytics.
6. Add `CODEOWNERS` (candidate here), SECURITY.md (reporting via private vulnerability reporting), CONTRIBUTING.md, CODE_OF_CONDUCT.md, issue forms and PR template (already in the export).
## Backup and recovery
Keep a bare mirror of the private repo before export; keep the signed export tarball and `EXPORT_MANIFEST.json`; a ruleset can be set to `disabled` or deleted by the admin at any time; a bad tag is superseded by a new tag, never moved.

## Verified on 2026-12-03 (public repository, free plan, read back through the API)
- Rulesets are available and ACTIVE for this public repository: `main` (pull request, linear history, the seven required checks, no force push or deletion; admin bypass in pull-request mode) and `v*` tags (no update, no deletion). Actions require full-SHA pinning with a read-only default token; Dependabot alerts and security updates, private vulnerability reporting, secret scanning with push protection and Discussions are enabled.
- The earlier 'NOT confirmed' items above are therefore confirmed for this repository and plan.
