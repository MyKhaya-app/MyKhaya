# Authentication Architecture

## Product activity and authentication timestamps

`User.last_login_at` records session establishment. `Session.last_seen_at` and
trusted-device timestamps describe authentication/session use. They are not
product activity signals.

`User.last_activity_at` is the product-level Last Active value. It is advanced
only by the authenticated, content-free `POST /api/v1/activity/heartbeat`
endpoint, using server time and the central five-minute throttle. Ordinary
authenticated API reads, bootstrap, polling, token renewal, push registration,
and background jobs do not advance it. The consumer app sends heartbeats only
while authenticated and foreground/visible, using the shared browser
visibility and Capacitor app-state lifecycle handling.

Initial authentication supports registration, email verification, sign-in, sign-out, refresh or server session rotation, password reset, session listing and per-device revocation.

Email verification is controlled by `MYKHAYA_EMAIL_VERIFICATION_ENABLED` and defaults
to enabled. Disabling it skips verification-token delivery, marks newly registered
accounts as verified, and permits existing unverified accounts to sign in. This is
intended for local development; deployments that rely on email identity must keep it
enabled.

Browser authentication uses Secure, HttpOnly, appropriately scoped cookies and CSRF protection where required. Mobile clients use secure platform storage.

Reusable tokens are high entropy, expiring, revocable and stored only as hashes. Account status and Home membership are checked server-side for protected operations rather than trusted solely from long-lived token claims.

An anonymised user is a terminal authentication state. Anonymisation removes
password and external identities, MFA records and challenges, passkeys, push
registrations and one-time action tokens, and revokes sessions and trusted
devices. Pending provider and recovery ceremonies also re-check lifecycle
state at redemption. The PCC exposes a recent-auth, Owner/Administrator-only,
audited and idempotent cleanup action for records anonymised before this full
cleanup was introduced; it never returns or logs credential material.

PCC also exposes a separate terminal-only cleanup action for a remaining Apple
or Google association on an anonymised user. It locks and removes only the
selected external identity, preserves the tombstone and all historical Home,
billing and legal records, and does not reactivate the account. It requires
recent privileged authentication, administrator MFA, an explicit reason and
confirmation, and is limited to Owner, Administrator and Security roles.
Active and archived users continue to use the normal provider unlink rules.

PCC password recovery distinguishes first-password setup from a password
reset. Verified, active Apple/Google-only users can receive a single-use,
expiring setup link without losing their provider identity; users with an
existing password receive the existing reset link. Both paths require recent
PCC authentication, role authorization, rate limiting and existing notification
templates. Migration `0128` adds the setup token purpose; its downgrade is
intentionally a no-op because PostgreSQL enum values cannot be safely removed.

Platform administration does not use this session. It has separate identities, `mk_admin_*` host-only cookies, idle and absolute deadlines, recent-auth state, revocation and mandatory-MFA enforcement as documented in `administrative-authentication.md`.

The provider-neutral identity foundation stores optional Apple and Google
identities in `external_identities`. The stable key is `(provider,
provider_subject)`; provider email is nullable metadata only, so Apple private
relay addresses are supported without using email for implicit account linking.
The table is additive. Apple sign-in and authenticated Apple linking use the
existing browser session issuer; native bearer, managed-child and
platform-administrator authentication remain separate. Apple identities are
never linked from an email match alone. An unlinked Apple callback creates a
short-lived, single-use recovery transaction containing verified provider
metadata only; the browser must explicitly choose existing-account linking or
new registration before a `User` row is created. Provider registration preserves
only the approved internal Beta entry paths (`/register?beta=1` and
`/onboarding?beta=1`) through the short-lived OAuth flow. An invitation is
rechecked against the verified provider email and the central signup policy both
before the account-choice option is shown and again at final registration; the
Beta marker alone never authorises account creation.
The account-choice screen is exclusive until that choice is made. New Apple
and Google registrations must confirm a server-normalized display name;
provider metadata is only an initial value and missing provider names never
become a generic account name. Native registration repeats the current
signup-policy check at final redemption before creating the user.

Every new-account path (`/auth/register`, including Home invitations and the
Founding Beta, Apple and Google web registration, and native provider
redemption) **requires** a `country_code`: the person's Country or region
preference, validated against the ISO dataset (D-24 as amended, Location
Services §21.17). It is checked first, identically for every path, so it is
never an account-discovery signal. A missing value is refused with a message
that also tells a stale page to refresh. Nothing is preselected or inferred.
It is set only when an account is created, never on an existing account.
Managed children are exempt. `GET
/public/signup-state` advertises `country_preference_supported: true`; the web
offers and sends the field only when it does, so a newer frontend never sends
it to an older API, which would refuse the unknown field. See
[Location Services §21.15](location-services.md).

Database ownership, provider-subject lookup, metadata refresh, linking,
concurrency conflict handling and safe unlinking live in the provider-neutral
`mykhaya.external_identities` service. Provider boundaries supply only a
verified stable subject and provider metadata. Unlinking refuses to remove a
user's final usable password, passkey or external identity, where an external identity counts only if its provider is enabled in this environment. It locks the user row, so concurrent unlinks for one user cannot both pass that check. PCC Owners and Administrators can disconnect an Apple or Google identity through the same service (see "User Authentication tab" in [Platform Control Centre](platform-control-centre.md)). That is an audited unlink from MyKhaya, not OAuth token revocation at the provider, and the user is sent an account-security email. Apple retains its
own OAuth state, nonce, code exchange, JWT validation and recovery-transaction
storage; a future Google ceremony can use the same identity service without
introducing a second account-linking policy.

Phase 3 exposes Apple web sign-in, explicit recovery choices and authenticated
Sign-in Methods management. Phase 4 adds Google web sign-in through the same
provider-neutral identity, recovery, legal-consent, MFA and session-completion
boundaries. The
deployment-only `MYKHAYA_APPLE_*` and `MYKHAYA_GOOGLE_*` settings use secret
typed fields where applicable; no provider secret is stored in
`platform_settings` or returned by an API. The provider-status routes and PCC
Authentication & Security view do not expose provider secrets. Apple is enabled
only when its deployment configuration is complete and the server-side
ceremony is explicitly enabled; Google is enabled only when its deployment
configuration is complete and explicitly enabled.
The default Apple callback is
`{MYKHAYA_PUBLIC_WEB_URL}/api/v1/auth/apple/callback`; deployments may set
`MYKHAYA_APPLE_REDIRECT_URI` when their registered Apple Service ID uses a
different canonical public origin. That exact URI must be registered in Apple
Developer.

Consumer MFA uses the existing Phase 4.5 pre-auth handoff when
`MYKHAYA_BROWSER_MFA_HANDOFF_ENABLED=true`; the setting remains false by
default. Phase 5A supports only authenticator-app TOTP and verified-account
email codes. TOTP secrets are encrypted with the application secret using a
purpose-specific HKDF/Fernet key, while email challenge codes are stored only
as keyed hashes in short-lived, single-use database records. Both methods
complete by consuming the pre-auth transaction and issuing the ordinary
opaque browser session. Native bearer sign-in (password, Apple, Google) and
native renewal enforce the same consumer policy through a separate native
pre-auth transaction bound to a client redemption verifier, completed by
`/auth/mobile/mfa/*`; a native request carries no app-authenticity proof, so
it cannot be exempt (see
[Consumer MFA enforcement](../engineering/consumer-mfa-enforcement.md)).
Managed-child authentication and Platform Control Centre MFA are separate
flows. Session rotation never extends a session while
consumer MFA is required (the rotated session keeps the original expiry), is
bound to its transport (browser rotation is cookie-only, native rotation is
bearer-only) and keeps the trusted-device link so device revocation still
applies (see the session lifecycle section of
[Consumer MFA enforcement](../engineering/consumer-mfa-enforcement.md)). Browser passkey login uses
the same completion seam as password and Apple login: when browser MFA is
required, a passkey establishes pre-authentication but does not silently bypass
the configured second-factor policy. Browser trusted-device renewal is blocked
and the device revoked when a required browser MFA policy becomes active, so a
previously issued renewal credential cannot bypass the new policy.
