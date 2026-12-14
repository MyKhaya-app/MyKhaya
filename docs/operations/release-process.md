# Release Process

## Codex handoff

1. Develop on `dev`.
2. Run `make release-check` — the single canonical local command covering
   everything the `quality` GitHub Actions workflow validates outside of its
   own image builds: `python infrastructure/scripts/validate_version.py`,
   `python -m unittest discover -s infrastructure/tests`, Compose
   resolution/port-publish validation for all three environments, Caddy
   config validation (`Caddyfile.dev`, same image/flags as CI), the Alembic
   head count, ruff (lint + format check), canonical `mypy mykhaya`, `tsc`,
   `eslint`, the backend/frontend test suites, and the frontend Docker
   `check` build target. This exists specifically so a
   release candidate can never be reported green locally while
   `python infrastructure/scripts/validate_version.py` (or any of the other
   steps it wraps) would immediately fail in CI — see the "quality /
   application" workflow for the authoritative step list.
3. Run `make security-check` — the Docker/network-heavy scanner suite,
   deliberately kept out of `release-check` so every-commit local runs stay
   fast. Mirrors the parallel jobs in `.github/workflows/security.yml`
   one-for-one (same images, flags, and pinned versions): Gitleaks
   full-history secret scan, `pip-audit`, Trivy filesystem HIGH/CRITICAL,
   Semgrep OWASP Top Ten, Checkov (Dockerfile + GitHub Actions), and Syft
   SBOM generation.
4. **Both `make release-check` and `make security-check` must pass before a
   candidate is reported ready** — neither alone is sufficient. Do not claim
   release readiness on the strength of `release-check` alone.
5. Confirm one Alembic head (covered by `make release-check`) and document
   rollback constraints.
6. Report the exact commit and whether `dev` is ready.

The closure validation basis was DEV commit `9a8e6eee13232f8405c7c6eef01d9444054c0325`, plus the uncommitted remediation changes listed in the handoff. This is working-tree evidence, not a claim about a remote GitHub SHA until the changes are committed and CI reruns.

The stable-release workflow installs the repository-pinned Node `22.23.4` and
pnpm `10.14.0` toolchain before invoking the existing Make targets. This keeps
tag validation equivalent to the normal quality workflow; it does not remove or
weaken any application, migration, build or security gate.

Native iOS validation and archive commands must preserve the committed Swift
package lockfile by passing
`-disableAutomaticPackageResolution -onlyUsePackageVersionsFromResolvedFile`
to `xcodebuild`. `mac-bootstrap.sh` and the alternate-icon gate apply these
flags automatically; manual archive commands are documented in
`docs/mobile/ios-environments.md` and `docs/mobile/ios-mac-audit-checklist.md`.
The Xcode GUI Archive action cannot receive these command-line flags, so a GUI
archive is not reproducible package-resolution evidence. Check
`Package.resolved` and repository status before and after any GUI archive.

Migration `0125_service_monitoring` has a deliberate downgrade limitation:
its downgrade removes monitoring-created incidents and incident updates with
no administrator author before restoring the historical non-null constraints.
Production rollback is therefore backup/forward-recovery based; do not run an
Alembic downgrade against live production data merely to force older code to
run.

Migrations `0133_app_themes_feature_key` and `0134_app_themes` (Seasonal
Themes) add the `app_themes` value to the `feature_key` type and seed a disabled
`app_themes` feature flag. Code from before them reads every feature-flag row
through a strict enum, so once 0134 commits the previous release's feature
matrix and PCC Modules fail and its readiness check reports a revision
mismatch; a code-only rollback is not possible. A failure inside 0134 leaves
revision 0132 plus the unused enum value, which previous code tolerates. Deploy
them with the maintenance-mode recovery boundary in
[DEV deployment](dev-deployment.md#failure-behavior-and-rollback); recovery is
roll-forward or a fresh-database restore. The 0134 → 0132 downgrade (it removes
only the three theme tables and the flag row) is an emergency contingency that
needs separate Owner approval.

Migrations `0143_user_country_code` and `0144_user_country_reminder` (Location
Services Batch 1A and B.1) are additive. As with any schema change, the
previous images cannot start once `0144` is applied, so recovery is
roll-forward or a fresh-database restore. If the Owner approves the emergency
downgrade, run `alembic downgrade 0143_user_country_code` from the **B.1**
image before deploying the `3fb4522f` images: it drops only the reminder
dismissal timestamps. Never go below `0143` without the explicit
`-x allow_country_preference_loss=true` authorisation, because that removes
people's country preferences. Location Services settings need no action: the
B.1 additions live in a separate `location_services_extensions` row
(rehearsal recorded in the
[Location Services spec, §21.17](../architecture/location-services.md)).

Current release evidence must distinguish repository/CI results from operator
evidence. Production provider settings, branch protection, deployed SHAs,
backup restore results and live monitoring remain unverified until an
authorised operator records them.

## Anthony's release actions

1. Merge approved `dev` into `main`.
2. Confirm main CI passes.
3. Create GitHub Release/tag `vX.Y.Z` on the intended main commit.
4. On production run `make prod-update RELEASE=vX.Y.Z`.
5. Confirm the reported deployed tag, SHA and health checks.

The GitHub release tag is the production version source of truth and becomes the
application version. Development always reports version `dev` and channel
`development`; the commit SHA provides exact code traceability. Runtime code
does not query GitHub for version information. No separate `VERSION`-file bump is
required before creating a release.

No workflow creates a tag, GitHub Release, merge or deployment automatically.
