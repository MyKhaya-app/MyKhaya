# CI security scanning and validation

This explains how the CI security scanners run, how a finding is triaged and
recorded, and the full procedure for validating a release candidate.

`.github/workflows/quality.yml` and `.github/workflows/security.yml` run on
pushes to `dev`, `main` and `release/**`, and on pull requests to `dev` and
`main`. Locally, `make release-check` mirrors the quality workflow and
`make security-check` mirrors the security workflow one-for-one: same images,
flags and pinned versions (see
[Release process](../operations/release-process.md)). Treat GitHub Actions as
the final authority. A candidate is not CI-clean until both workflows pass on
its exact SHA.

## Scanners

| Job | Tool (pinned) | Scope | Fails on |
|---|---|---|---|
| `secrets` | Gitleaks v8.28.0 | Full Git history of **every ref the checkout fetched** (`fetch-depth: 0` fetches all branches and tags) | Any finding not listed in `.gitleaksignore` |
| `python-dependencies` | pip-audit | `apps/api` dependencies | Known vulnerable package |
| `filesystem` | Trivy 0.64.1 | Repository files, vulnerability and misconfiguration | HIGH or CRITICAL |
| `semgrep` | Semgrep 1.172.0, `p/owasp-top-ten` | `apps/` | Any finding |
| `checkov` | Checkov 3.2.451 | Dockerfiles and GitHub Actions | Any failed check |
| `sbom` | Syft v1.30.0 | Repository | Generation error |
| `container-image` | Trivy 0.64.1 | The built `api` (runtime target; also runs worker, scheduler and migrations) and `web` images, including OS packages | HIGH or CRITICAL with a fix available |
| `security-gate` | — | Aggregates the jobs above | Any job not successful |

### Temporary FastAPI/OpenTelemetry compatibility constraint

`apps/api/pyproject.toml` temporarily constrains `opentelemetry-api` to
`>=1.45.3,<1.46`. FastAPI 0.165.x currently calls the OpenTelemetry logging API
with positional arguments, while OpenTelemetry 1.46 makes the corresponding
parameters keyword-only. Without the constraint, a clean resolver installation
can produce a runtime `TypeError` on an otherwise ordinary API request.

This is a compatibility boundary, not a security suppression. The constraint
must remain in place until a FastAPI release is confirmed to use the compatible
OpenTelemetry logging call. Removal requires, in a fresh API image, a passing
minimal telemetry request regression test, the full API suite, `pip-audit`, and
the complete Quality and Security workflows on the exact candidate SHA. Any
future OpenTelemetry upgrade must also retain a clean Trivy runtime-image scan.

Do not widen or remove this constraint solely because a newer package resolves;
update it only after the compatibility checks above pass and this note is
reviewed alongside the dependency change.

### Container image findings

`container-image` covers what `filesystem` can't see: packages that come from
the base image and `apt`. It publishes a complete JSON report for each image as
the `trivy-image-api` and `trivy-image-web` artifacts. The report covers every
severity, including findings with no released fix. The job fails on any HIGH or
CRITICAL finding that has a fix available.

Nothing is suppressed. A HIGH or CRITICAL finding with no upstream fix (Debian
status `affected`, `fix_deferred` or `will_not_fix`) can't be cleared by
updating. It stays in the report and is triaged like any other finding: record
the package, the reachability assessment, the compensating controls and a
review date, then recheck it when Debian publishes a fix. A fixable finding is
remediated by rebuilding on an updated base image or package, never by
ignoring it.

When a minimal package-only remediation is safer than a broad OS upgrade, the
Dockerfile may pin the exact fixed Debian package version in every shipped stage.
Those pins are deliberate fail-closed build inputs: when Debian supersedes the
version, the pin must be reviewed and advanced to the next fixed version rather
than silently resolving an unrelated package set. Pin every installed binary
package built from the affected Debian source package (for example all of
util-linux's, or both of glibc's), so the set stays version-consistent.

Alpine keeps only the newest build of each package in its repository, so an
exact pin would break as soon as Alpine publishes the next fix. The web runtime
therefore uses minimum versions (`apk add 'pkg>=fixed-version'`): the build
still fails closed when the fixed version is unavailable, and nothing else is
upgraded. Remove these floors once the pinned `node` base image includes them.
JavaScript transitive dependencies are raised the same way with a major-scoped
`pnpm.overrides` entry (for example `cross-spawn@7`).

Current OS-package and transitive remediations (verify the fixed version in the
distribution index or OSV before changing any of them):

| Advisory | Package(s) | Fixed version | Where |
|---|---|---|---|
| CVE-2025-6020 | libpam-modules, libpam-modules-bin, libpam-runtime, libpam0g | 1.5.2-6+deb12u3 (exact) | `apps/api/Dockerfile`, both stages |
| CVE-2026-124851 | libzstd1 | 1.5.4+dfsg2-5+deb12u1 (exact) | `apps/api/Dockerfile`, both stages |
| CVE-2026-85091 | zlib1g | 1:1.2.13.dfsg-1+deb12u1 (exact) | `apps/api/Dockerfile`, both stages |
| CVE-2026-53613 (DLA-4976-1) | util-linux, util-linux-extra, bsdutils, mount, libblkid1, libmount1, libsmartcols1, libuuid1 | 2.38.1-5+deb12u4 (exact; bsdutils carries epoch `1:`) | `apps/api/Dockerfile`, both stages |
| CVE-2026-136270 (DLA-4975-1) | libc6, libc-bin | 2.36-9+deb12u15 (exact) | `apps/api/Dockerfile`, both stages |
| CVE-2026-150246 (DLA-4990-1) | login, passwd | 1:4.13.1+dfsg1-0+deb12u1 (exact) | `apps/api/Dockerfile`, both stages |
| CVE-2026-140044 | busybox, busybox-binsh, ssl_client | ≥ 1.37.0-r32 | `apps/web/Dockerfile` runtime |
| CVE-2026-107494, CVE-2026-124709 | libcrypto3, libssl3 | ≥ 3.5.10-r0 | `apps/web/Dockerfile` runtime |
| CVE-2026-137199 (GHSA-ghv9-86vm-4v8m) | cross-spawn (build tooling, via eslint and @ionic/utils-subprocess) | ≥ 7.1.0 (resolves 7.1.2) | root `package.json` `pnpm.overrides` |

Because Gitleaks scans every fetched ref, a release branch's security run can
report a finding that exists only on another branch (for example `dev`). The
candidate's `.gitleaksignore` must then carry that fingerprint too.

## Triage

Never print or paste a detected value. Reproduce with `--redact` and a JSON
report written outside the repository, then classify from metadata (rule, file,
line, commit, branches containing it, value length and shape, known live-key
prefixes, and whether the same value appears in any real `.env`). For each
finding, decide:

1. **Genuine credential.** Stop. Do not commit or push CI changes. Record the
   service and exposure scope without the value. The service owner must revoke
   or rotate it. Rewriting history needs separate approval. An ignore entry
   never substitutes for rotation.
2. **Synthetic fixture or false positive.** Prefer a source fix where it removes
   the finding (for example a generated per-run value). Findings in commits that
   are already pushed cannot be removed without rewriting history, so they get
   an exact fingerprint in `.gitleaksignore`.

`.gitleaksignore` entries are exact `commit:file:rule:line` fingerprints, each
under a comment that says why it is safe. Never add path-wide, rule-wide or
directory-wide exclusions, a `.gitleaks.toml` allowlist, or `--no-git`.

### Recorded dispositions (2026-11-08, candidate `f1dacd5`)

| # | Rule | Location (commit) | Where | Classification | Live access | Action |
|---|---|---|---|---|---|---|
| 1–5 | `generic-api-key` | `compose.e2e.yml` lines 45, 57, 73, 94, 111 (`6d5f78c`) | Current tree and history (release branch only) | Synthetic E2E `MYKHAYA_SECRET_KEY`, explicitly labelled "e2e"/"synthetic", used only by the disposable E2E stack (`MYKHAYA_ENVIRONMENT=development`). Not in any real `.env`. | None | Five exact fingerprints. No rotation. |
| 6 | `generic-api-key` | `apps/api/tests/test_billing_config.py` line 131 (`bc22202`) | History on `dev` only, not in the candidate's history | The already-reviewed SEC-18 synthetic Stripe placeholder (documented placeholder suffix, far too short to be a Stripe key), moved to a new line on `dev` | None | One exact fingerprint. No rotation. |

### Social-auth integration dispositions (2026-11-09, commit `a80415d`)

The social-auth integration introduced five identical synthetic OAuth fixture
matches in `compose.e2e.yml`. Each is used only by the disposable development
E2E stack, is not loaded from a real environment, and cannot access a live
provider or production system. The current fixture remains explicitly marked
as synthetic; replacing it would not remove these already-committed historical
matches without rewriting history.

The remediation is limited to these five exact historical fingerprints:

| Rule | Location | Fingerprint scope | Disposition |
|---|---|---|---|
| `generic-api-key` | `compose.e2e.yml:45` | `a80415d:compose.e2e.yml:generic-api-key:45` | Synthetic fixture; exact ignore |
| `generic-api-key` | `compose.e2e.yml:57` | `a80415d:compose.e2e.yml:generic-api-key:57` | Synthetic fixture; exact ignore |
| `generic-api-key` | `compose.e2e.yml:73` | `a80415d:compose.e2e.yml:generic-api-key:73` | Synthetic fixture; exact ignore |
| `generic-api-key` | `compose.e2e.yml:94` | `a80415d:compose.e2e.yml:generic-api-key:94` | Synthetic fixture; exact ignore |
| `generic-api-key` | `compose.e2e.yml:111` | `a80415d:compose.e2e.yml:generic-api-key:111` | Synthetic fixture; exact ignore |

Reproduce the historical validation from a fresh clone with full history:

```powershell
docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:latest detect `
  --source=/repo --redact --no-banner --log-opts=--all
```

Review findings by rule, file, line, commit and fingerprint only. Never print
or copy the fixture value. The scan must return no findings after these exact
dispositions are present; any new fingerprint or any finding outside this
table requires separate investigation.

### Previously assessed historical findings

These are genuine credential exposures in published history. They have already
been investigated and given a disposition. A future audit or review cites the
existing finding ID and does not raise the same historical commit as a new
finding. The audit report holds the authoritative disposition; this table only
points to it.

| Finding | Fingerprint | Source remediation | Revocation | Authoritative record |
|---|---|---|---|---|
| SEC-18: historical DVLA UAT credential exposure | `32b102ab29fcb88c2ecb27edbb13f4e76b7cd336:.env.example:generic-api-key:70` | Complete (removed in `d31892e`; re-verified 2026-11-21) | Not independently verified (Owner action) | [Security audit 2026-10, SEC-18 disposition record](../security/MYKHAYA_SECURITY_AUDIT_2026-10.md#sec-18-disposition-record-historical-dvla-uat-credential-exposure) |

Each exception is an exact fingerprint for that one historical occurrence. It
does not cover the same value or any other credential in another commit, file
or line. A recurrence of that kind is a new finding and follows
**Genuine credential** triage above.

## Synthetic fixture conventions

- Make synthetic values obviously synthetic: include `synthetic`, `e2e`,
  `test` or a documented placeholder suffix (`abc123`, `xyz123`, `db123`). Never
  use the shape of a real key's random payload.
- Generate a value at runtime when a test only needs uniqueness (for example
  per-run passwords, provider subjects and keys). The E2E OAuth provider
  generates its RSA signing key at start-up.
- Never reuse a real deployment's value in a fixture, compose file or example
  file. Synthetic stacks must not load the repository `.env`.
- A new synthetic literal that Gitleaks flags gets its own fingerprint and
  rationale in the same change, never a broader exclusion.

## Semgrep cryptographic fixture triage

The Semgrep `p/owasp-top-ten` registry rules are resolved at scan time. On
2026-12-11, the exact pinned image digest
`sha256:65dcd4408adda7c183a6b4550cb1e9b19f7f627a6fbb7e0559bd466bedc44d7b`
and the unchanged CI command reported zero findings for the pre-housekeeping
commit. On 2026-12-12, the same image digest, command and unchanged affected
files reported twelve cryptographic findings. The changed input was therefore
the upstream registry ruleset, not application code or the scanner image.

The twelve findings are synthetic test fixtures. Nine remain as exact,
line-scoped suppressions because P-256 is required for Apple Sign In ES256 and
APNs signing, and is also required by fixtures that validate the Apple P-256
configuration contract:

| File | Lines | Disposition |
|---|---:|---|
| `apps/api/tests/test_apple_auth.py` | 29, 51 | Preserve P-256 for Apple client-secret and identity-token ES256 fixtures; line-scoped `insufficient-ec-key-size` suppressions. |
| `apps/api/tests/test_apple_private_key_config.py` | 15, 110 | Preserve P-256 for valid Apple PEM and encrypted-P-256 rejection fixtures; line-scoped `insufficient-ec-key-size` suppressions. |
| `apps/api/tests/test_auth_providers.py` | 29 | Preserve P-256 for the enabled Apple provider configuration fixture; line-scoped `insufficient-ec-key-size` suppression. |
| `apps/api/tests/test_dev_secrets_roles.py` | 35 | Preserve P-256 while testing role-scoped Apple secret loading; line-scoped `insufficient-ec-key-size` suppression. |
| `apps/api/tests/test_native_push.py` | 26 | Preserve P-256 for APNs ES256 bearer signing; line-scoped `insufficient-ec-key-size` suppression. |
| `apps/api/tests/test_process_roles.py` | 51 | Preserve P-256 while testing Apple credential isolation; line-scoped `insufficient-ec-key-size` suppression. |
| `apps/api/tests/test_secret_registry.py` | 73 | Preserve P-256 for the APNs secret-registry fixture; line-scoped `insufficient-ec-key-size` suppression. |

The three RSA-2048 fixtures had no exact compatibility requirement. They are
now RSA-3072 fixtures, so they require no Semgrep suppression:

| File | Lines | Disposition |
|---|---:|---|
| `apps/api/tests/test_apple_private_key_config.py` | 28 | Upgraded to RSA-3072; the Apple negative test still rejects a valid non-EC key without weakening validation. |
| `apps/api/tests/test_native_push_fcm.py` | 37 | Upgraded to RSA-3072; FCM's RS256 assertion path has no 2048-bit requirement. |
| `apps/api/tests/test_secret_registry.py` | 79 | Upgraded to RSA-3072; the registry test requires only a valid FCM PEM fixture. |

These suppressions do not apply to production code, files, directories or the
rules generally. They do not alter key validation, signing, provider
configuration, negative assertions or fail-closed behaviour.

The Semgrep scan also emitted three timeout warnings while still completing
successfully: two in `models.py` and one in `routers/platform.py`. Both the CI
workflow and `make security-check` now use `--timeout 20`, which gives the
affected rules more analysis time without excluding files, rules or findings.
The next security run must confirm that all three warnings disappear; any
remaining timeout is recorded rather than treated as proof of complete
coverage.

## Container health checks

Checkov `CKV_DOCKER_2` requires a `HEALTHCHECK` in every Dockerfile. A health
check must test genuine readiness using only what the image already contains,
run as the image's non-root user on a read-only root filesystem, and must not
change application or test state.

The E2E OAuth provider (`infrastructure/e2e/Dockerfile.oauth-provider`) checks
its internal JWKS endpoint with the Python standard library. It is healthy only
when the synthetic signing key (`kid` `synthetic-e2e-key`) is served. It never
calls `/authorize` (which advances the synthetic profile sequence) or the token
endpoint (which consumes codes). Timing: interval 10s, timeout 3s, start
period 10s, 3 retries. Verified 2026-11-08: healthy in about 8s as user
`65532:65532` with `--read-only`, and unhealthy (exit 1) when the provider
process is not running.

## Release-candidate validation procedure

1. Confirm the workspace HEAD and the remote branch SHA. The tree must be clean
   apart from the reviewed change.
2. `make release-check`. This is the quality workflow: version validation,
   infrastructure tests, Compose and Caddy validation, a single Alembic head,
   ruff, format, mypy, `eslint .`, `tsc`, backend and frontend tests and the
   frontend `check` build.
3. `make security-check`. This must run in a real clone with full history,
   because a linked worktree's `.git` file is not visible inside the Gitleaks
   container ("0 commits scanned" means the scan did not run). To match CI, scan
   a fresh clone of the GitHub repository at the candidate SHA, so every remote
   branch is included.
4. API tests run in an isolated, fresh test stack
   (`infrastructure/scripts/run-tests.sh`). Reruns against the same database
   are not equivalent (see [Known test debt](test-debt.md)).
5. The migration rollback smoke test and production image builds run in the
   quality workflow on Linux. Report them as unverified if they were not run
   locally.
6. Push only after steps 1–3 pass. Then confirm both workflows on the exact SHA
   from the push-event run list
   (`gh run list --branch <branch> --event push`), not from a pull-request
   query.

## Known limitations

- Gitleaks scans every ref fetched by CI, so other branches' history can fail a
  release branch's `secrets` job.
- `make release-check` and `make security-check` are POSIX make targets. On
  Windows, run the equivalent Docker commands from the workflow files, or use
  WSL.
- The E2E harness (`infrastructure/e2e/run-e2e.ps1`) needs Docker plus
  Playwright browsers. It is not part of either CI workflow. Run it once per
  browser project (`-BrowserProject chromium|webkit|mobile`). Concurrent
  projects share one synthetic provider profile sequence and fail (see the
  [E2E README](../../infrastructure/e2e/README.md)).
