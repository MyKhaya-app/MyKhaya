# Platform Control Centre

## Decision

The Control Centre is a management plane within the FastAPI/Next.js modular monolith, isolated by the `admin.mykhaya.app` hostname, `/api/v1/platform` API namespace, platform-only identities and roles, and `mk_admin_*` cookies. It is never mounted at `mykhaya.app/admin`.

Platform roles are independent of Home membership: Platform Owner, Platform Administrator, Support Operator, Security Operator and Read-only Operator. Every route declares allowed roles server-side. Household Owner and Administrator roles have no effect.

## Privacy boundary

The API exposes operational account and Home metadata only. It does not query or return calendar, list, task, note, plan, meal, poll, message, child-profile, location or uploaded content. There is no impersonation or general “browse user data” route.

Exceptional future content access requires a separate design: record scope, elevated permission, reason, recent authentication, expiry, permanent audit, visible banner and appropriate owner notification.

## Control state

- Implemented: hostname/network gates, isolated sessions, role authorization, recent-auth checks, confirmation/reason schemas, immutable application audit API, bounded metadata lists, suspension/session revocation, notes, health, jobs, a schema-driven administrator-facing operational settings UI (see "Platform settings" below) with a consumer-safe allow-listed config endpoint, global feature flags, security/audit views, incident management, and Platform-Admin-managed SMTP and Web Push (VAPID) configuration.
- Implemented feature controls: global and Home override management, role checks, recent authentication, explicit confirmation/reason and administrative audit events.
- Implemented administrator MFA: the environment policy is resolved at login, unenrolled
  administrators are placed into setup, and password-only login is rejected when
  `MYKHAYA_ADMIN_MFA_REQUIRED=true`. TOTP setup/verification, WebAuthn/passkey
  registration and login, credential management, recovery codes, role-gated reset,
  and console-only break-glass recovery are implemented in the platform router.
- Production gate: keep `MYKHAYA_ADMIN_MFA_REQUIRED=true`, enrol and verify at least
  one factor for every production administrator, and record a successful login and
  recovery-code ceremony against the configured admin origin/RP ID. The enrolment,
  authenticator possession, and live-origin checks are operational evidence outside
  this source tree; they must be complete before production acceptance.
- Job manual retry and independent status hosting remain separate future work. A
  password-only production administration mode is not approved.

## Location Services

**Platform → Location Services** (`/settings/location-services`, API `GET`/`PUT /platform/location-services`) holds the structured `location_services` platform setting (decision D-5): the provider's emergency switch, minimum query length, debounce, result count, provider timeout and rate limits. Every value is bounded and capped by deployment ceilings (`MYKHAYA_LOCATION_MAX_*`); PCC can lower a limit but never raise it. It also holds the private Photon destination (protocol, private IP address, port; decision D-13), bounded by the deployment allowlist `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`, which the page shows read-only. Every role can read; Owner and Administrator can change the operational values, with recent authentication, a reason and confirmation, audited as `location_services.settings_changed`. Only the Owner can change the destination, audited as `location_services.destination_changed`. The page shows the destination, whether it is usable and why not, per-API-process circuit states, the monitoring state of `location.photon`/`location.lookup`, and aggregate daily counters. It shows no searches, places, events, Homes or people. Geoapify is shown locked (decision D-9). The global on/off switch stays in Modules & Features (`location_search`).

Release B.1 adds two settings: `max_results_expanded` (5–20, capped by `MYKHAYA_LOCATION_MAX_EXPANDED_RESULTS`) and `previous_locations_enabled`. It also adds a **Dataset** card: Photon's data date, age, last successful check and freshness (Current, Aging, Stale or Unknown). The card is read from a record written by scheduled monitoring at most every 6 hours, so opening the page never contacts Photon; it is an internal diagnostic only. See [Location Services](location-services.md).

## Personal app themes

Modules & Features shows **App themes** (`app_themes`) as a global switch only: it is a per-person capability, so PCC's per-Home feature control refuses it (409) and no Home override can exist ([ADR 0015](adr/0015-personal-app-themes.md)). Per-theme kill switches and availability windows are stored in `platform_themes` / `platform_theme_windows`; they are managed in **Platform → Themes**. Every operator role can view, and only Owner and Administrator can change. Changes require recent authentication, a reason and confirmation, are recorded in `platform_audit` (`app_theme.*`), and are validated server-side (`mykhaya.theme_admin`). Classic MyKhaya is protected and cannot be changed. Disabling a theme resets every selection (`selections_reset_at`). No CSS, HTML, scripts, URLs or artwork can be supplied. In Modules & Features, App themes is classified as a "Platform capability". See [Personal app themes](app-themes.md).

## SMTP configuration precedence

Outbound email transport has one authoritative operational source: the enabled
Platform-Admin stored configuration. Environment SMTP is retained only as an explicit
development/test fallback for isolated local runs:

1. **Platform Admin stored configuration** (`platform_smtp_settings` table, one row,
   password encrypted at rest — see `mykhaya.secrets_crypto`) — used when the stored row
   has `enabled=true` and always wins over environment SMTP.
2. **Development/test fallback** — when no enabled stored row exists and
   `MYKHAYA_EMAIL_DELIVERY_CONFIGURED=true`, environment settings may be used only when
   `MYKHAYA_ENVIRONMENT` is `development` or `test` (for example, Mailpit).
3. **Unconfigured** — neither an enabled stored row nor an allowed local fallback exists.
   Email-dependent journeys are
   blocked with a clear "email not configured" condition rather than failing silently.

The environment path supports the same three connection-security options as the stored
path (`MYKHAYA_SMTP_CONNECTION_SECURITY=none|starttls|tls`, `tls` being implicit TLS —
typically port 465), plus `MYKHAYA_SMTP_TIMEOUT_SECONDS` and `MYKHAYA_SMTP_REPLY_TO`. In
production, once `MYKHAYA_EMAIL_DELIVERY_CONFIGURED=true`, `Settings` refuses to start
with `MYKHAYA_SMTP_HOST`/`MYKHAYA_EMAIL_FROM` still pointed at this repo's
development-only defaults (Mailpit, `*.local`) — see
`docs/architecture/notification-engine.md` "Email".

The SMTP password is encrypted at rest with a Fernet key derived (HKDF-SHA256) from
`MYKHAYA_SECRET_KEY`; rotating that secret invalidates stored SMTP passwords the same way
it invalidates sessions, so it must be re-entered after a `SECRET_KEY` rotation. The
password is never returned by any API response; leaving the password field blank on
update retains the existing credential, and a separate "clear stored password" action
exists for explicit removal. Every settings change, credential replacement, disable, and
test-email attempt is written to the platform audit log without secret values.

## Push (VAPID) configuration precedence

Identical model to SMTP, using `MYKHAYA_PUSH_DELIVERY_CONFIGURED` as the explicit
env-managed switch (mirroring `MYKHAYA_EMAIL_DELIVERY_CONFIGURED`) rather than inferring
it from whether the VAPID key vars happen to be set:

1. **Environment variables** (`MYKHAYA_PUSH_DELIVERY_CONFIGURED=true`, with
   `MYKHAYA_VAPID_PUBLIC_KEY`/`MYKHAYA_VAPID_PRIVATE_KEY`/`MYKHAYA_VAPID_SUBJECT`) —
   always wins when set. The Platform Admin Push page shows read-only fields and rejects
   writes with `409`.
2. **Platform Admin stored configuration** (`platform_push_settings` table, one row,
   private key encrypted at rest via `mykhaya.secrets_crypto`) — used only when the
   environment switch is off and the stored row has `enabled=true`.
3. **Unconfigured** — push-dependent delivery is skipped (not queued, not failed) rather
   than erroring.

Keys are generated in-app (`POST /platform/push/vapid-settings/generate-keys`) using
`py_vapid`; the public key is safe to expose (it's sent to browsers as the
`applicationServerKey`), the private key is encrypted the same way the SMTP password is
and is never returned by any API response. **Rotating keys immediately invalidates every
currently registered device** — there is no way to re-derive a subscription's usability
against a new key pair, so every device must re-subscribe (a fresh `enableNotifications()`
call on the household side). The admin UI requires explicit rotation confirmation and
states this consequence before proceeding; it is not a silent operation.

## Stripe configuration precedence

Configured through the Platform Control Centre's Payments page
(`GET/PUT /platform/payments/stripe...`). Structurally similar to SMTP/push
(`PlatformStripeSettings`, single row, secrets encrypted at rest via
`mykhaya.secrets_crypto`, never returned by any API response) but with two
deliberate differences:

1. **Test and Live credentials are stored in entirely separate columns**, since a
   payment provider must never let one mode's key be mistaken for the other's — see
   `mykhaya.models.PlatformStripeSettings` and `mykhaya.billing.config.StripeConfig`.
2. **The stored row, once `enabled`, takes precedence *over* the
   `MYKHAYA_STRIPE_*` environment variables** — the reverse of SMTP/push's
   environment-wins precedence. Precedence order:
   1. **Platform Admin stored configuration** (`platform_stripe_settings`, `enabled=true`)
      — authoritative once enabled. If the active mode's stored configuration is
      incomplete (a required field missing, or a key that doesn't match the selected
      mode's `sk_test_`/`sk_live_` prefix), `resolve_stripe_config` returns
      `configured=False` with an `incomplete_reason` and does **not** fall through to
      the environment or to the other mode — mixing sources, or silently running Live
      on Test credentials, is exactly what this precedence exists to prevent.
   2. **Environment variables** (`MYKHAYA_STRIPE_BILLING_CONFIGURED=true`) — the
      original bootstrap/fallback path, unchanged in behaviour, used only when the
      stored row is absent or disabled. The Payments page shows these fields
      read-only ("managed by deployment environment") and rejects writes with `409`.
   3. **Unconfigured** — no stored row and no environment configuration. Billing
      operations fail cleanly (`StripeNotConfiguredError` → `503`); MyKhaya still
      boots and the Control Centre remains reachable to repair the configuration.

Every consumer of Stripe configuration (checkout/portal session creation, webhook
verification, price resolution, billing health, reconciliation, the readiness CLI)
calls `mykhaya.billing.config.resolve_stripe_config(settings, db)` — there is exactly
one resolution path; nothing reads `Settings.stripe_*` directly outside that function.
A **Test Stripe connection** action (`POST /platform/payments/stripe/test-connection`)
makes one safe, read-only Stripe API call (account retrieval) against the currently
active mode — never a charge, customer, or subscription — and is rate-limited,
audited, and requires recent re-authentication, matching the SMTP test-email action's
security posture. Every settings change, secret replacement/removal, mode change, and
connection test is written to the platform audit log without secret values.

## Platform settings (generic key/value)

Ordinary administrator-managed operational configuration — the things a Platform Owner
should be able to change during normal operation without editing `.env`, touching the
database directly, or redeploying — lives in one generic table (`platform_settings`,
one row per key, added in migration `0002_platform_control_centre`) with its schema
defined centrally in `mykhaya.platform_settings.SETTINGS_SCHEMA`
(`SettingDefinition`: key, label, description, section, value type, python type, risk,
runtime effect, and whether it may be exposed to consumer clients). `GET`/`PUT
/platform/settings/{key}` (`mykhaya.routers.platform`) are the only way to read or
write it; both require an authenticated Platform Owner and `PUT` additionally requires
recent re-authentication (`require_recent_auth`) — identical to every other sensitive
PCC mutation. This is deliberately a much simpler model than SMTP/Push/Stripe above:
there is exactly one generic table, not a bespoke one per integration, because these
settings have no secret material and no complex per-integration resolution logic.

**Precedence** (same "stored row wins, environment is only a fallback" shape as
SMTP/Push):
1. **Platform-Admin stored row** — once an Owner saves a value via PCC, it is
   canonical and always wins.
2. **Environment default** — used only when no stored row exists yet, and only for
   the small number of keys that have one defined (see
   `mykhaya.platform_settings.resolve_environment_fallback`; today only
   `service_status_url`, which falls back to `Settings.status_url`).
3. **Unset** — no stored row and no environment default. The PCC Settings page
   (`apps/web/app/control-centre/settings/page.tsx`) renders this as a genuinely
   empty control ("Not yet set") — never the word "Unavailable", which was a UI bug
   in the previous generic-table rendering of this endpoint, not a real state.

**`service_status_url`** — the page Help & Support sends consumers to for MyKhaya's
status. Bootstraps from `Settings.status_url` (the same env var that also names the
hardened `/status` host, `MYKHAYA_STATUS_URL` — e.g. `https://status.dev.mykhaya.app`
in development) purely as a *default*; once a Platform Owner saves an explicit value
via PCC, that stored value is canonical and fully independent of the env var from then
on. **`Settings.status_url` itself is not, and must never become, live-editable** — it
also gates `mykhaya.routers.status.enforce_status_host`'s Host-header check for the
hardened status-hosting subdomain and is validated at startup
(`validate_admin_and_status_url_configuration`) against `trusted_hosts`/`cors_origins`;
changing it at runtime without redeploying would desynchronise it from those checks and
break the hardened status host. `service_status_url` and `status_url` are two
deliberately separate concepts: one is an administrator-facing informational link,
the other is infrastructure/security configuration.

**Consumer-safe exposure** — `GET /api/v1/config/public`
(`mykhaya.routers.public_config`, unauthenticated) is the *only* window consumer
clients have into `platform_settings`. It builds a brand-new response containing
exclusively the keys `SETTINGS_SCHEMA` marks `consumer_visible=True` (today just
`service_status_url`) — it never accepts a caller-supplied key list and never returns
the full schema for a client to filter. Every `/api/v1/*` response already gets
`Cache-Control: no-store` from `mykhaya.main`'s `security_and_limits` middleware, so a
PCC change to a consumer-visible setting is effective on the very next request — no
cache to invalidate, no restart required. The consumer Help & Support page
(`apps/web/app/help-support/page.tsx`) fetches this endpoint and opens the URL via
`openExternalUrl` (native `Browser.open`/browser `window.open`) — it never links to a
hardcoded environment-specific URL.

**Runtime enforcement is tracked explicitly, not assumed** - `SettingDefinition`'s
`runtime_effect` field records whether a setting is actually consumed by running code
(`"effective"`), purely informational with no behavioural claim (`"informational"`), or
a placeholder nothing reads yet (`"not_enforced"`). PCC renders a "Not yet enforced by
the application" caption for `"not_enforced"` only, and a sensitive+not-enforced
setting's confirmation dialog says exactly that. Today `default_locale` and
`default_timezone` are the only `"not_enforced"` settings (see below); every other
access/security/availability setting is `"effective"` and has tests for both states in
`apps/api/tests/test_platform_runtime_enforcement.py`.

All enforcement reads the `platform_settings` row **per request** through
`mykhaya.platform_runtime` (never cached, never copied into `Settings`), so a PCC change
applies on the next request on every API worker - no redeploy or restart.

| Setting | Enforced by |
| --- | --- |
| `maintenance_mode` | `main.maintenance_gate`, a router dependency on every consumer router (inside CORS, so the 503 is readable by browsers/native). Answers HTTP 503 `{code: "maintenance_mode"}` + `Retry-After`. Exempt: health, `/config/public`, `/status`, every `/platform/*` (PCC) router. Web/native show `MaintenanceScreen`. Background workers are **not** paused. |
| `registration_enabled` | `platform_runtime.evaluate_signup_policy` -> `POST /auth/register`, Apple account creation, `join_beta`, waitlist, `GET /public/signup-state`. |
| `invite_only_mode` | Same resolver. Ordinary signup needs a valid Home invitation; Founding Beta needs a valid Beta (waitlist) invitation, validated by the API; `join_beta` rejects uninvited joins (using the same rule, `platform_runtime.registration_invitation_required`, so deployment `invitation_only` is enforced there too). Apple sign-up is refused (it cannot carry an invitation). With places free, the waitlist stays open so people can ask for an invitation. |
| `signup_mode` | Same resolver (Normal / Beta only / Mixed / Closed). Closed now also stops the ordinary password path (previously only the deployment value did). |
| `allowed_registration_domains` | Same resolver; exact, case-insensitive domain match on every new-account path, invited or not. Empty = no restriction. |
| `email_verification_required` | `platform_runtime.email_verification_required` in register + login. No stored value -> deployment default (`email_verification_enabled`). In production it can never be lowered (PUT is rejected and the resolver refuses to relax it). |
| `invitation_expiry_days` | `routers/invitations.py` create + resend (default 7). Already-issued invitations keep their expiry. Calendar-share invitations are a different mechanism and unchanged. |
| `maximum_homes_per_user` | `require_home_capacity_for_user` on create-Home, accept-invitation, approve-join-request and Beta Home creation. Unset = no cap; existing memberships untouched. |
| `maximum_members_per_home` | `entitlements.get_limit("home.max_members")` - a platform-wide ceiling that can only *lower* a plan limit, so every existing member-limit check (invite, accept, join approve, child create, calendar) honours it. |
| `driveway_dvla_enabled`, `service_status_url` | Already enforced (`routers/driveway.py`, `routers/public_config.py`). |

**Signup precedence** (most restrictive wins; no combination can be looser than any one
input; sign-in is never consulted): maintenance (503 everywhere) > deployment
`registration_mode == "closed"` > `registration_enabled == false` > `signup_mode ==
"closed"` > `signup_mode` selects the open path (normal / beta / both) > invitation
requirement (`invite_only_mode` OR deployment `invitation_only`) narrows that path >
`allowed_registration_domains` applies to every path. Beta flow: waitlist -> reserved Beta
invitation -> registration -> email verification -> `join_beta`; with invite-only on, a
Beta registration without a valid reserved invitation for that email is refused at
`/auth/register`.

**Waitlist availability** is decided once, by `founding_beta.beta_availability`, and both
`GET /public/signup-state` (`waitlist_available`) and `POST /public/beta/waitlist` use it, so
the waitlist is offered exactly when it accepts sign-ups. It is open when the programme's
waitlist is enabled, registration is enabled (and not closed by the deployment), the Beta
path is open or `signup_mode` is Closed, and places can't simply be taken: they are full,
others are already waiting, an invitation is required, or registration is closed. The POST
answers identically for a new and an already-listed email (no enumeration), is limited per
client IP (10/hour) and, overall, to `MYKHAYA_BETA_WAITLIST_DAILY_CAP` new entries per UTC
day (default 100; over the cap every request gets the same 429).

**Deliberately not wired - `default_locale`, `default_timezone`.** Both duplicate
deployment settings that already exist (`MYKHAYA_DEFAULT_LOCALE`, `MYKHAYA_DEFAULT_TIMEZONE`).
No code consumes a locale at all, and the timezone fallback is read from `Settings` at ~10
notification/worker call sites; routing a second source of truth into those without a
single resolver would create exactly the duplicate-configuration problem this change
avoids. They stay `"not_enforced"` (PCC says so) until a decision is made to either
retire them or give the notification engine one shared resolver.
`platform_display_name`, `support_contact_address`, `privacy_notice_version` and
`terms_version` are `"informational"` (administrator-facing labels / reference values);
the legal-document version that users actually accept is governed by the Legal documents
mechanism, not by these.

**What stays environment/secret-only and must never become a PCC-editable
`platform_settings` row**: database URL, Redis URL, `secret_key`, SMTP
password/host/port (`platform_smtp_settings` already exists as the correct
Platform-Admin-managed path for the *non-secret* SMTP fields — see above), VAPID/APNs
private keys, Stripe secret/webhook keys, and any future OAuth client secret. Secrets
never touch `platform_settings`, and no endpoint here returns one even read-only.

### Authentication & Security provider status

The PCC Authentication & Security page reads Apple and Google provider health
from the same centralized provider-state module used by the API. It displays
configuration metadata only: provider secrets remain deployment-managed and
are never returned to the browser. Operator access uses the existing PCC role
authorization; configuration-health tests additionally require recent
authentication and create an immutable platform audit event. There is no PCC
secret-write path, provider enable/disable mutation, OAuth callback, or new
session flow is introduced by the PCC. A complete Apple configuration is
reported as enabled only when the deployment flag is explicitly enabled; the
PCC has no secret-write or provider-disable control, so shutdown remains an
infrastructure change subject to the deployment runbook.

## User account details: Country or region

The user detail (`GET /api/v1/platform/users/{id}`, Owner, Administrator and Support) includes the person's own Country or region preference (`country_code`). Account Details shows it by name, or "Not set". This is limited, read-only visibility approved by the Owner (Location Services decision D-29). No PCC route changes it; only the person can, on their Profile. Country filters, registration dashboards and country statistics are out of scope.

## User Authentication tab

**People → Users → user → Authentication** gives Support and administrators an
operational view of how a consumer account signs in, without exposing identity
data. It is served by `GET /api/v1/platform/users/{id}/authentication` (Owner,
Administrator and Support, the same roles as the user detail) and contains:

- **Authentication & MFA**: the effective MFA requirement, where it comes from
  (platform default, a Home policy, a user-specific override or the rollout
  setting), allowed and enrolled methods, and the existing policy override
  form. The form is shown only to roles that can change the policy.
- **Connected Sign-in Methods**: for Apple and Google, whether an identity is
  connected, when it was connected, and when it was last used (set on linking
  and on every successful sign-in with that provider), plus a warning when the
  provider is turned off in this environment. It also shows whether password
  sign-in is available (with its last change) and how many active passkeys
  exist. Provider subject identifiers, provider email addresses, tokens and
  credential material are never returned.
- **Sessions & Trusted Devices**: active session and trusted-device counts and
  the latest session activity, with the existing **Revoke all sessions** action
  for roles that already have it.
- **App & Push Registrations**: active and disabled iOS/Android push
  registrations, their APNs environment and last-seen time, and the number of
  active web push subscriptions. Push tokens, installation identifiers and
  device labels are never returned, and app versions are not recorded.
- **Recent Authentication Activity**: up to ten recent events with fixed
  labels, drawn from the user's own authentication audit events (sign-in,
  MFA outcome, Apple/Google sign-in, connect/disconnect, sign-out, password
  reset, authenticator changes) and from succeeded administrative actions on
  the user (session revocation, password-reset email, suspension, MFA policy,
  provider disconnection). Audit metadata is never returned. Failed password
  attempts and passkey changes are not recorded per user, so they cannot
  appear. Refused administrative attempts remain in the full Audit log. The
  user-side read uses the partial index `ix_audit_actor_created`
  (`audit_events (actor_user_id, created_at) WHERE actor_user_id IS NOT
  NULL`, migration 0127, built concurrently).

The user detail response carries `viewer_permissions`, derived from the same
role tuples the mutation routes enforce, so the UI hides controls a role cannot
use. Every route still enforces its own role server-side.

### Administrative Apple/Google disconnection

`POST /api/v1/platform/users/{id}/sign-in-methods/{apple|google}/disconnect`
removes the link between a provider identity and the MyKhaya account by calling
the provider-neutral `unlink_external_identity` service, the same service the
user's own Sign-in Methods page uses. It:

- is restricted to **Platform Owner and Administrator**. Support can see the
  status but cannot disconnect, because removing a sign-in method can lock a
  user out of a method they rely on;
- requires recent administrator authentication, explicit confirmation and a
  reason of at least 10 characters;
- is refused with `409` when the provider is the user's last usable sign-in
  method. Usable means a password, an unrevoked passkey, or another linked
  provider that is enabled in this environment. A linked identity for a
  provider that is switched off does not count, because it cannot be used to
  sign in. The refusal is audited with `failure_category="last_sign_in_method"`;
- is idempotent: an identity that is already disconnected returns
  `changed: false`, writes nothing and sends nothing;
- locks the user row inside the service, so concurrent unlinks for one user
  (by the user and by an administrator) cannot both pass the last-method
  check;
- records `user.external_identity_disconnected` in the administrative audit
  (acting administrator, target user, provider, time and reason). The user's
  own audit row `external_identity.unlinked` is written with no user actor and
  `initiated_by: platform_administrator`, so it never claims the user did it;
- sends the user an `account.sign_in_method_disconnected` security email
  through `notify()`. It is a mandatory, non-disableable account-security
  type, so preferences cannot suppress it. The email names the provider and
  explains what was and was not changed. It never includes the provider
  identifier, provider email, the administrator or the reason. It is queued
  only after the disconnection and its audit row are committed, in a separate
  step. A failure there is logged and returned as `user_notified: false` (the
  PCC message then tells the operator to contact the user), and never reverses
  the disconnection. Its idempotency key is the removed identity's row ID, so
  a retry cannot send it twice. Actual delivery is the worker's outbox
  delivery with its normal retries.

It is **not** OAuth token revocation. It does not contact Apple or Google,
revoke the user's grant there, or change their provider account. It also does
not end sessions, and does not touch Homes, data or subscription. The user can
reconnect the provider from their own Sign-in Methods page, or sign in with the
provider again and explicitly link it to their account through the existing
recovery flow.

### Support troubleshooting workflow

1. Open the user's **Authentication** tab and check **Connected Sign-in
   Methods**. A "turned off in this environment" warning means the provider
   is disabled in deployment configuration, not that the user's account is at
   fault.
2. Check **Recent Authentication Activity** for failed Apple/Google sign-ins or
   MFA failures, and **Sessions & Trusted Devices** for whether the user is
   signed in anywhere.
3. If a provider link is broken (for example the user cannot complete Apple
   sign-in and needs to relink), confirm the user has another way to sign in,
   then ask an Owner or Administrator to **Disconnect** it with the support
   ticket reference as the reason. The user receives a security email and can
   then reconnect it. If PCC reports that the email could not be queued, tell
   the user directly.
4. Use the existing **Send password-reset email** or **Revoke all sessions**
   actions where appropriate. Disconnecting a provider does neither.
