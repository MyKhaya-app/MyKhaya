import os
from email.utils import parseaddr
from functools import lru_cache
from ipaddress import ip_network
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, EllipticCurvePrivateKey
from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from mykhaya.db_credentials import (
    connection_url,
    database_credential_problems,
    production_database_problems,
)
from mykhaya.process_roles import (
    ProcessRole,
    ProcessRoleError,
    api_presence_problems,
    application_role_violations,
    grants,
    migrate_role_violations,
    normalise_role,
    raise_if_problems,
    scheduler_presence_problems,
    synthetic_role_violations,
)
from mykhaya.secret_files import read_secret
from mykhaya.secret_registry import (
    MIGRATION_SECRET_REGISTRY,
    SECRET_REGISTRY,
    resolve_secret_files,
)
from mykhaya.url_validation import is_valid_http_url


def resolve_app_version() -> str:
    """Use deployment-injected metadata; local source runs identify as dev.

    Production deployment injects the Git release tag through MYKHAYA_VERSION.
    Development deployment injects the literal value ``dev``.

    "unknown" is deliberately not treated as a meaningful override even
    though it's present as a literal env var value in several places
    (compose.yml's `${MYKHAYA_VERSION:-unknown}` substitution, the
    Dockerfiles' `ARG MYKHAYA_VERSION=unknown`) — those exist so a build/run
    never fails for lacking the var, so local source runs fall back to ``dev``.
    """
    override = os.environ.get("MYKHAYA_VERSION", "").strip()
    if override and override != "unknown":
        return override
    return "dev"


class MigrationSettings(BaseSettings):
    """The only configuration the Alembic migrator reads (migrations/env.py).

    It deliberately declares no secret_key: schema migrations never sign, hash
    or decrypt anything, so the migrate role can run with MYKHAYA_SECRET_KEY
    absent. With MYKHAYA_PROCESS_ROLE unset a key that is present is ignored and
    never stored here (legacy deployments still pass one). With
    MYKHAYA_PROCESS_ROLE=migrate, the process may hold only the migration
    database credential: the key, any other credential and any presence flag
    are rejected (MK-SEC-001 SEC-089). Every application role keeps using
    Settings, which still requires the key and fails closed without it. It
    reads the process environment only: unlike Settings it declares no .env
    fallback (see service-configuration-contracts).
    """

    model_config = SettingsConfigDict(
        env_prefix="MYKHAYA_", extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "production"] = "development"
    # repr=False: the legacy form of this URL carries the password.
    database_url: str = Field(
        default="postgresql+asyncpg://mykhaya:mykhaya@postgres:5432/mykhaya", repr=False
    )
    # SEC-086/086a: the migration password (K-03) from a file, attached to the
    # URL object in-process (mykhaya.db_credentials). Only the *_FILE form is
    # accepted; see MIGRATION_SECRET_REGISTRY.
    database_password: SecretStr | None = None
    database_password_file: str | None = None
    process_role: ProcessRole | None = None

    @model_validator(mode="before")
    @classmethod
    def resolve_secret_files(cls, data: Any) -> Any:
        return resolve_secret_files(data, MIGRATION_SECRET_REGISTRY)

    @field_validator("process_role", mode="before")
    @classmethod
    def blank_process_role_means_unset(cls, value: object) -> object:
        return normalise_role(value)

    @model_validator(mode="after")
    def validate_database_credentials(self) -> "MigrationSettings":
        problems = database_credential_problems(self.database_url, self.database_password)
        if self.environment == "production":
            problems += production_database_problems(
                self.database_url,
                explicit="database_url" in self.model_fields_set,
                password=self.database_password,
            )
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def database_connect_url(self) -> URL:
        return connection_url(self.database_url, self.database_password)

    @model_validator(mode="after")
    def enforce_migrate_role(self) -> "MigrationSettings":
        if self.process_role is None:
            return self
        if self.process_role != "migrate":
            raise ProcessRoleError(
                f"MYKHAYA_PROCESS_ROLE={self.process_role}: migrations run only with the "
                "migrate role"
            )
        raise_if_problems(
            "migrate",
            migrate_role_violations(
                os.environ,
                database_url=self.database_url,
                database_url_explicit="database_url" in self.model_fields_set,
                database_password_present=self.database_password is not None,
            ),
        )
        return self


class Settings(BaseSettings):
    # hide_input_in_errors: a validation error must never echo the raw input,
    # which includes the session secret and credential-bearing URLs.
    model_config = SettingsConfigDict(
        env_prefix="MYKHAYA_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "production"] = "development"
    legal_test_mode_production_allowed: bool = False
    registration_mode: Literal["closed", "invitation_only", "open"] = "open"
    version: str = Field(default_factory=resolve_app_version)
    # repr=False: the legacy form of this URL carries the password.
    database_url: str = Field(
        default="postgresql+asyncpg://mykhaya:mykhaya@postgres:5432/mykhaya", repr=False
    )
    # SEC-086/086a: the application database password (K-02) from a file,
    # attached to the URL object in-process (mykhaya.db_credentials). Only the
    # *_FILE form is accepted; MYKHAYA_DATABASE_URL must then carry no password.
    database_password: SecretStr | None = None
    database_password_file: str | None = None
    # MK-SEC-001 SEC-103: which process this configuration belongs to. Unset
    # (the default, and every current deployment) changes nothing; when set,
    # credentials follow the §6.3 matrix in mykhaya.process_roles.
    process_role: ProcessRole | None = None
    redis_url: str = "redis://redis:6379/0"
    secret_key: SecretStr = Field(min_length=32)
    # File sources for secrets (MYKHAYA_<NAME>_FILE) are declared in the central
    # registry (mykhaya.secret_registry, SEC-093) and resolved before validation
    # by resolve_secret_files, so each value keeps its SecretStr type and every
    # existing check. At most one source may be set for each secret.
    secret_key_file: str | None = None
    # Sensitive-field keyrings (mykhaya.crypto) — deliberately independent of
    # secret_key so rotating the session secret can never make encrypted
    # household data unreadable. Production supplies them as read-only files
    # mounted into api/worker/scheduler only; the *_KEYS environment variables
    # are a development/test fallback and are rejected in production (see
    # reject_environment_supplied_field_keys). See mykhaya.crypto.config and
    # docs/operations/sensitive-field-keys.md.
    field_encryption_keys_file: str = "/run/secrets/mykhaya/field-encryption-keys.json"
    blind_index_keys_file: str = "/run/secrets/mykhaya/blind-index-keys.json"
    field_encryption_keys: SecretStr | None = None
    blind_index_keys: SecretStr | None = None
    # Phase 2A: nothing encrypts with these keys yet, so unprovisioned keyrings
    # are allowed by default. Set true to make a missing keyring fatal at startup.
    sensitive_field_keys_required: bool = False
    # Phase 2B: also write Driveway registration/VIN as ciphertext alongside
    # the authoritative plaintext columns. Off by default; when on, a vehicle
    # write fails (rather than writing plaintext only) if no field-encryption
    # keyring is usable. See mykhaya.driveway_sensitive.
    driveway_field_encryption_write: bool = False
    # Phase 2D: read Driveway registration/VIN ciphertext-first (decrypting
    # with the field keyring), falling back to plaintext ONLY where the
    # ciphertext column is NULL. Independent of the write flag. Off by
    # default: reads then use plaintext exactly as before.
    driveway_field_encryption_read: bool = False
    public_web_url: str = "http://localhost:8080"
    admin_url: str = "http://admin.localhost:8080"
    status_url: str = "http://status.localhost:8080"
    # The direct-to-API origin for native/bearer clients (ADR 0010) — never
    # proxied through the Next.js web app the way public_web_url/admin_url
    # are. Its host must be listed in trusted_hosts (validated below) but
    # this value itself — the API's own origin — never needs to appear in
    # cors_origins, which lists allowed *caller* origins, not the API's own.
    #
    # The caller origin that DOES need to be in cors_origins is
    # public_web_url (dev.mykhaya.app / mykhaya.app): the Capacitor iOS
    # shell is a *live-frontend* WKWebView (apps/ios-shell) that loads that
    # exact real web page and runs its JS in it, so a native login/session
    # request is a genuine cross-origin fetch from a loaded web page —
    # exactly as CORS-subject as any browser tab, complete with a real
    # Origin header and preflight for non-simple requests (see
    # NativeMyKhayaClient in packages/api-client/src/native-client.ts). It
    # is NOT a raw native HTTP client outside a web-page context, which is
    # the (false, for this architecture) assumption a previous version of
    # this comment made — that mistaken assumption was the root cause of
    # native iOS login failing silently (CORS preflight rejected, before
    # the request ever reached an endpoint).
    native_api_url: str = "http://api.localhost:8080"
    cors_origins: list[str] = ["http://localhost:8080"]
    trusted_hosts: list[str] = ["localhost", "127.0.0.1", "api", "api.mykhaya.app"]
    cookie_secure: bool = True
    cookie_domain: str | None = None
    session_minutes: int = Field(default=60 * 24 * 14, ge=15, le=60 * 24 * 30)
    browser_mfa_handoff_enabled: bool = False
    trusted_device_days: int = Field(default=90, ge=7, le=365)
    trusted_device_activity_update_hours: int = Field(default=24, ge=1, le=168)
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_password_file: str | None = None
    # Mirrors PlatformSmtpSettings.connection_security's values (mykhaya.models) exactly
    # — same three options as the Platform-Admin-managed SMTP path, including implicit
    # TLS (typically port 465), not just STARTTLS. Kept as a plain Literal rather than
    # importing that enum: mykhaya.models imports mykhaya.db, which imports
    # mykhaya.config, so importing mykhaya.models here would be circular.
    smtp_connection_security: Literal["none", "starttls", "tls"] = "none"
    # How long to wait on the SMTP connection/handshake before giving up — the worker
    # already retries with backoff on failure, so this only bounds a single attempt.
    smtp_timeout_seconds: int = Field(default=10, ge=1, le=60)
    # Distinct from email_from's address so a bounce/reply mailbox can differ from the
    # sending identity without a Home/Reply-To workaround at the notify() call sites.
    smtp_reply_to: str | None = None
    email_delivery_configured: bool = False
    email_from: str = "MyKhaya <hello@mykhaya.local>"
    support_notification_email: str | None = None
    email_verification_enabled: bool = True
    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_private_key_file: str | None = None
    vapid_subject: str | None = None
    push_delivery_configured: bool = False
    apns_team_id: str | None = None
    apns_key_id: str | None = None
    apns_bundle_id: str = "app.mykhaya.mobile"
    apns_private_key: SecretStr | None = None
    apns_private_key_file: str | None = None
    apns_delivery_configured: bool = False
    # Firebase Cloud Messaging (Android native push, Phase 5) — mirrors the
    # APNs fields above exactly: three plain values taken directly from a
    # Firebase service-account JSON (`project_id`, `client_email`,
    # `private_key`), never the JSON file itself. Env-only, like APNs — no
    # Platform-Admin-managed path exists for either native provider (unlike
    # Web Push's VAPID keys, which also support platform_settings storage).
    fcm_project_id: str | None = None
    fcm_client_email: str | None = None
    fcm_private_key: SecretStr | None = None
    fcm_private_key_file: str | None = None
    fcm_delivery_configured: bool = False
    # Deployment-managed external sign-in configuration. Secrets never enter
    # platform_settings or API responses; explicit enablement does not itself
    # implement a provider ceremony.
    apple_sign_in_enabled: bool = False
    apple_client_id: str | None = None
    apple_native_client_id: str | None = None
    apple_service_id: str | None = None
    apple_team_id: str | None = None
    apple_key_id: str | None = None
    apple_private_key: SecretStr | None = None
    apple_private_key_file: str | None = None
    apple_redirect_uri: str | None = None
    native_apple_return_uri: str | None = None
    apple_authorize_url: str = "https://appleid.apple.com/auth/authorize"
    apple_token_url: str = "https://appleid.apple.com/auth/token"  # noqa: S105 — a URL
    apple_jwks_url: str = "https://appleid.apple.com/auth/keys"
    google_sign_in_enabled: bool = False
    google_client_id: str | None = None
    google_native_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_client_secret_file: str | None = None
    google_redirect_uri: str | None = None
    native_google_return_uri: str | None = None
    google_authorize_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_url: str = "https://oauth2.googleapis.com/token"  # noqa: S105 — a URL
    google_jwks_url: str = "https://www.googleapis.com/oauth2/v3/certs"
    # Stripe billing (Phase 3) — deliberately environment-only, unlike SMTP/push,
    # which also support a Platform-Admin-managed DB override. A payment
    # provider's credentials are rotated through infrastructure, not typed into
    # an admin text field, and Stripe secrets never touch the database — see
    # docs/architecture/commercial-entitlements.md#stripe-provider-boundary.
    stripe_secret_key: SecretStr | None = None
    stripe_secret_key_file: str | None = None
    stripe_webhook_secret: SecretStr | None = None
    stripe_webhook_secret_file: str | None = None
    stripe_publishable_key: str | None = None
    # Price IDs, never monetary amounts — the actual sellable price is always
    # read from Stripe at request time (mykhaya.billing.pricing), so a price
    # change is "update these two IDs", never a code or migration change.
    stripe_family_monthly_price_id: str | None = None
    stripe_family_annual_price_id: str | None = None
    stripe_ultimate_monthly_price_id: str | None = None
    stripe_ultimate_annual_price_id: str | None = None
    stripe_billing_configured: bool = False
    # Phase 7's deliberate go-live gate — deployment configuration, not a
    # Platform Control Centre toggle (see "Do not implement a remote live
    # toggle casually" in docs/architecture/commercial-entitlements.md). A
    # conscious operator action, separate from Stripe merely being
    # configured: existing Stripe-backed Homes, webhooks, renewals,
    # cancellations, the Customer Portal and reconciliation all keep working
    # regardless of this flag — it only gates *new* Checkout Session
    # creation. Defaults false everywhere, including production, so
    # deploying code never itself enables paid acquisition.
    stripe_billing_acquisition_enabled: bool = False
    stripe_ultimate_acquisition_enabled: bool = False
    # Driveway / DVLA Vehicle Enquiry Service. A single active environment
    # selector (never inferred from endpoint URL shape) picks between two
    # fully separate credential/endpoint pairs — there is no fallback from a
    # misconfigured UAT to production, and an unset environment is a valid,
    # fully-supported "Not configured" state (manual vehicle entry keeps
    # working). See docs/operations/deployment.md#driveway-dvla-integration-uat.
    dvla_environment: Literal["uat", "production"] | None = None
    dvla_uat_endpoint: str | None = None
    dvla_uat_api_key: SecretStr | None = None
    dvla_uat_api_key_file: str | None = None
    dvla_production_endpoint: str = (
        "https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles"
    )
    dvla_production_api_key: SecretStr | None = None
    dvla_production_api_key_file: str | None = None
    driveway_lookup_rate_limit: int = Field(default=10, ge=1, le=100)
    # Conservative DVLA VES controls. These are deployment-wide safeguards,
    # intentionally below the provider's documented default ceiling.
    dvla_request_budget_per_second: int = Field(default=1, ge=1, le=2)
    dvla_refresh_cooldown_seconds: int = Field(default=86400, ge=60, le=604800)
    dvla_refresh_failure_backoff_seconds: int = Field(default=300, ge=30, le=3600)
    dvla_refresh_lock_seconds: int = Field(default=30, ge=5, le=120)
    # Driveway / DVSA MOT History API (OAuth 2.0 client credentials via
    # Microsoft Entra ID + an X-API-Key header — see
    # docs/operations/driveway-providers.md). Credentials are deployment
    # secrets only: never stored in the database, never shown in PCC. The
    # provider runs only when dvsa_enabled is true, every credential is set,
    # AND the PCC "driveway_dvsa_enabled" platform setting is on.
    dvsa_enabled: bool = False
    # A label for which DVSA credential set is installed (DVSA issues
    # credentials per registration; there is no separately documented
    # sandbox base URL). Shown in PCC; never changes which host is called.
    dvsa_environment: Literal["development", "production"] | None = None
    dvsa_api_base_url: str = "https://history.mot.api.gov.uk/v1/trade/vehicles"
    # The full token URL from the DVSA credentials email (it embeds the
    # Entra tenant ID), e.g. https://login.microsoftonline.com/<tenant>/oauth2/v2.0/token
    dvsa_token_url: str | None = None
    dvsa_scope: str = "https://tapi.dvsa.gov.uk/.default"
    dvsa_client_id: SecretStr | None = None
    dvsa_client_secret: SecretStr | None = None
    dvsa_api_key: SecretStr | None = None
    dvsa_client_id_file: str | None = None
    dvsa_client_secret_file: str | None = None
    dvsa_api_key_file: str | None = None
    # MK-SEC-001 SEC-101: non-secret presence flags. The scheduler's monitoring
    # only needs to know whether a provider is configured, so under
    # MYKHAYA_PROCESS_ROLE=scheduler these replace the DVLA keys, the DVSA
    # credentials and the Stripe webhook secret, which that role must not hold.
    # Ignored unless the role is scheduler; no deployment sets them yet.
    dvla_api_key_present: bool | None = None
    dvsa_credentials_present: bool | None = None
    stripe_webhook_secret_present: bool | None = None
    # The API is not granted the FCM key (K-09); the Control Centre's push
    # health card only states whether FCM is configured. Under the api (or cli)
    # role this flag replaces the key for that indicator. Never used to send.
    fcm_private_key_present: bool | None = None
    dvsa_timeout_seconds: float = Field(default=10.0, ge=1.0, le=30.0)
    # How long persisted MOT data counts as fresh before an "if stale"
    # refresh (vehicle detail open) calls DVSA again.
    dvsa_refresh_hours: int = Field(default=24, ge=1, le=24 * 30)
    # Per-user cap on MOT refresh requests per hour (manual + automatic).
    dvsa_refresh_rate_limit: int = Field(default=30, ge=1, le=1000)
    # Arbitrary-registration DVSA lookup is deliberately off until the
    # provider-use review and deployment approval are complete.
    dvsa_arbitrary_lookup_enabled: bool = False
    dvsa_arbitrary_lookup_rate_limit: int = Field(default=3, ge=1, le=30)
    vehicle_photo_storage_dir: str = "/data/vehicle-photos"
    vehicle_photo_max_upload_bytes: int = Field(default=20_971_520, ge=1024, le=52_428_800)
    request_body_limit: int = Field(default=1_048_576, ge=1024, le=2_097_152)
    avatar_storage_dir: str = "/data/avatars"
    # The transport ceiling protects the API from unbounded multipart bodies;
    # decoded pixel limits in avatars.processing protect memory separately.
    avatar_max_upload_bytes: int = Field(default=20_971_520, ge=1024, le=52_428_800)
    support_attachment_storage_dir: str = "/data/support-attachments"
    # ~10 MB ceiling per Phase 2A's agreed attachment controls — a separate
    # setting from avatar_max_upload_bytes since these are different upload
    # surfaces with different size expectations (a bug-report screenshot vs
    # a profile photo).
    support_attachment_max_upload_bytes: int = Field(default=10_485_760, ge=1024, le=52_428_800)
    meal_image_storage_dir: str = "/data/meal-images"
    meal_image_max_upload_bytes: int = Field(default=10_485_760, ge=1024, le=52_428_800)
    # Controlled storage for operator-uploaded Home migration packages. The
    # package is the only transport between environments; this path is never
    # accepted from package contents or request parameters.
    home_migration_storage_dir: str = "/data/home-migrations"
    legal_evidence_storage_dir: str = "/data/legal-evidence"
    vehicle_report_max_pdf_bytes: int = Field(default=10_485_760, ge=1024, le=52_428_800)
    # Outbound email of Vehicle Reports stays off until the Owner approves it.
    # Server-side kill switch, failing closed like dvsa_arbitrary_lookup_enabled.
    vehicle_report_email_enabled: bool = False
    # Brand fonts and logo for PDF rendering, copied into the API image from
    # apps/web/public at build time (never fetched over the network). Falls
    # back to the repository's apps/web/public when running from a checkout.
    vehicle_report_assets_dir: str = "/opt/mykhaya/report-assets"
    # How long a package file that hasn't completed an import may stay on
    # disk before the scheduler purges it (completed imports are removed
    # immediately). Packages are full plaintext Home copies — keep this short.
    home_migration_package_ttl_hours: int = Field(default=24, ge=1, le=168)
    # The `le` ceiling here is a schema safety bound, not a production recommendation
    # — it exists so test/CI environments (which register far more accounts per
    # window than a real deployment ever would) and unusual self-hosted deployments
    # can raise the value if genuinely needed. This is deliberately independent
    # of the 512x512 stored output size: normal phone originals are processed on
    # the server before storage.
    rate_limit_login: int = Field(default=10, ge=1, le=1000)
    rate_limit_register: int = Field(default=5, ge=1, le=1000)
    # Overall ceiling on *new* Founding Beta waitlist entries per UTC day, on
    # top of the per-IP limit, so a spread-out spam run can only add so much.
    # MYKHAYA_BETA_WAITLIST_DAILY_CAP.
    beta_waitlist_daily_cap: int = Field(default=100, ge=1, le=100_000)
    trusted_proxy_cidrs: list[str] = []
    default_timezone: str = "Europe/London"
    default_locale: str = "en-GB"
    week_start: Literal["monday", "sunday"] = "monday"
    admin_allowed_networks: list[str] = ["127.0.0.0/8", "::1/128"]
    admin_session_idle_minutes: int = Field(default=15, ge=5, le=60)
    admin_session_absolute_minutes: int = Field(default=480, ge=15, le=720)
    admin_recent_auth_minutes: int = Field(default=10, ge=1, le=30)
    admin_mfa_required: bool = True
    admin_bootstrap_enabled: bool = False
    # How often infrastructure/scripts/backup.sh is expected to run — purely for
    # the Control Centre's "is the latest backup overdue" health signal, not a
    # scheduling mechanism (the application never triggers backups itself).
    backup_expected_interval_hours: int = Field(default=26, ge=1, le=24 * 30)
    status_public_enabled: bool = True
    # Automated service monitoring (mykhaya.monitoring). Runs inside the
    # scheduler process; every observation, transition and alert is stored in
    # *this* environment's own database, so DEV and PROD never share monitoring
    # state. Disabling it does not make services look healthy: the public
    # status page reports Unknown for anything without a fresh observation.
    monitoring_enabled: bool = True
    # Internal targets for monitoring MyKhaya's own web and API services. These
    # are the Docker service addresses Caddy itself proxies to on the internal
    # `app` network (compose.yml), identical in DEV and PROD, so the monitor
    # checks the services from inside the trusted application environment and
    # never routes out through a public hostname, Cloudflare or NetBird. Blank
    # means the default. They prove internal component health only, not that
    # customers can reach MyKhaya over the internet.
    monitoring_web_url: str = "http://web:3000"
    monitoring_api_url: str = "http://api:8000"
    # Optional independent dead-man's-switch (e.g. a healthchecks.io check URL).
    # The scheduler pings it after each healthy monitoring cycle and pings
    # `<url><fail suffix>` while a critical component is unavailable, so an
    # external service raises the alarm if MyKhaya, its host, or its own email
    # delivery is down. A secret: the URL embeds the check's token.
    monitoring_watchdog_url: SecretStr | None = None
    monitoring_watchdog_url_file: str | None = None
    monitoring_watchdog_fail_suffix: str = "/fail"
    # Private infrastructure boundary (decision D-13, mykhaya.private_networks):
    # the private networks PCC-managed service destinations (Location
    # Services' Photon, central syslog/Graylog) may point at. A JSON or
    # comma-separated list of private CIDRs; environment-local, never
    # editable in PCC. Kept as raw text so a malformed value is reported as
    # "invalid" (fail closed) instead of stopping the API from starting.
    private_service_allowed_networks: str | None = None
    # How long a search result can be selected and saved (server-held
    # selection reference). Bounded; never extended by use.
    location_selection_ttl_seconds: int = Field(default=600, ge=60, le=1800)
    # Deployment ceilings. PCC's Location Services settings may lower these
    # limits but can never raise them.
    location_max_actor_per_minute: int = Field(default=40, ge=1, le=600)
    location_max_home_per_minute: int = Field(default=120, ge=1, le=2000)
    location_max_photon_per_second: int = Field(default=30, ge=1, le=200)
    location_max_photon_timeout_ms: int = Field(default=3000, ge=500, le=5000)
    # Ceiling for the one explicit "Show more places" request (D-17, §21.17).
    location_max_expanded_results: int = Field(default=15, ge=5, le=20)
    # BookStack documentation sync (mykhaya.docs_sync). The docs are bundled
    # into the image at build time (apps/api/Dockerfile); the branch label
    # defaults from the environment (production -> main, otherwise dev) and
    # is only used for the source notice and GitHub links. Everything else
    # (URL, token, book, schedule) is configured per environment in PCC.
    docs_sync_source_dir: str = "/app/docs"
    docs_sync_branch: str | None = None
    commit_sha: str = "unknown"
    build_time: str = "unknown"
    build_channel: Literal["development", "stable"] = "development"

    @field_validator("version", mode="before")
    @classmethod
    def resolve_blank_version(cls, value: object) -> object:
        """.env.example ships MYKHAYA_VERSION= (blank) with the comment
        "leave blank to use the repository VERSION file" — but a
        present-but-empty env var is still a value as far as pydantic-settings
        is concerned, so without this it silently overrides the default_factory
        with "", and FastAPI(version="") fails its own non-empty assertion at
        startup. Blank is treated as unset, not as an explicit empty override.

        The literal string "unknown" gets the same treatment, and for the
        same reason: compose.yml's `${MYKHAYA_VERSION:-unknown}` substitution
        and the Dockerfiles' `ARG MYKHAYA_VERSION=unknown` both put a real,
        present "unknown" env var in front of this field so a build/run never
        fails for lacking one — not to assert "the version really is unknown"
        over resolve_app_version()'s better sources (package metadata, the
        repository VERSION file). Without this, pydantic-settings uses that
        env var as the field's explicit value and default_factory —
        resolve_app_version() itself, which already has this exact "unknown
        env var isn't meaningful" rule for its *own* os.environ read — never
        runs at all, which is why About's Version card was showing the raw
        word "unknown" instead of the real version (see apps/web/app/about).
        """
        if isinstance(value, str) and (not value.strip() or value.strip() == "unknown"):
            return resolve_app_version()
        return value

    @field_validator("monitoring_web_url", "monitoring_api_url", mode="before")
    @classmethod
    def resolve_blank_monitoring_targets(cls, value: object, info: ValidationInfo) -> object:
        """`.env.example` ships these blank: blank means the internal default."""
        if value is None or (isinstance(value, str) and not value.strip()):
            if info.field_name == "monitoring_web_url":
                return "http://web:3000"
            return "http://api:8000"
        return value

    @field_validator(
        "dvsa_environment",
        "dvsa_token_url",
        "dvsa_client_id",
        "dvsa_client_secret",
        "dvsa_api_key",
        mode="before",
    )
    @classmethod
    def resolve_blank_dvsa_values(cls, value: object) -> object:
        """A present-but-empty DVSA variable means "not configured"."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("dvsa_token_url")
    @classmethod
    def validate_dvsa_token_url(cls, value: str | None) -> str | None:
        """Credentials are only ever posted to Microsoft Entra ID over HTTPS —
        a typo'd or hostile URL must not receive the client secret."""
        if value is None:
            return None
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.hostname != "login.microsoftonline.com":
            raise ValueError(
                "MYKHAYA_DVSA_TOKEN_URL must be the https://login.microsoftonline.com/... "
                "token URL from the DVSA credentials email."
            )
        return value

    @field_validator("dvsa_api_base_url")
    @classmethod
    def validate_dvsa_api_base_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(".api.gov.uk"):
            raise ValueError("MYKHAYA_DVSA_API_BASE_URL must be an https://*.api.gov.uk URL.")
        return value.rstrip("/")

    @field_validator("dvla_environment", mode="before")
    @classmethod
    def resolve_blank_dvla_environment(cls, value: object) -> object:
        """Same present-but-empty-env-var trap as resolve_blank_version above:
        .env.example ships MYKHAYA_DVLA_ENVIRONMENT= (blank) to mean "Not
        configured" (see the field's own docstring), but pydantic-settings
        treats a present, empty env var as the explicit value "" — which
        isn't a valid Literal["uat", "production"] member — rather than as
        unset. Blank must resolve to this field's real unset state, None.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "cors_origins",
        "trusted_hosts",
        "trusted_proxy_cidrs",
        "admin_allowed_networks",
        mode="before",
    )
    @classmethod
    def split_csv(cls, value: object) -> object:
        if isinstance(value, str) and not value.startswith("["):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("trusted_proxy_cidrs", "admin_allowed_networks")
    @classmethod
    def validate_networks(cls, value: list[str]) -> list[str]:
        for network in value:
            ip_network(network, strict=False)
        return value

    @model_validator(mode="before")
    @classmethod
    def resolve_secret_files(cls, data: Any) -> Any:
        """Resolve every registry *_FILE setting into its secret (SEC-093).

        A blank variable means unset. Setting both sources is rejected rather
        than silently preferring one; a role never reads a credential it is not
        granted. Files are read with the hardened reader (SEC-017).
        """
        return resolve_secret_files(data, SECRET_REGISTRY)

    @field_validator("secret_key")
    @classmethod
    def reject_default_secret(cls, value: SecretStr) -> SecretStr:
        lowered = value.get_secret_value().lower()
        if any(word in lowered for word in ("changeme", "development-only", "example-secret")):
            raise ValueError("MYKHAYA_SECRET_KEY must not be a documented placeholder")
        return value

    @field_validator("field_encryption_keys", "blind_index_keys", mode="before")
    @classmethod
    def resolve_blank_sensitive_keys(cls, value: object) -> object:
        """Compose blanks these explicitly for services that must never hold
        them; a present-but-empty variable means unset, not an empty keyring."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def reject_environment_supplied_field_keys(self) -> "Settings":
        if self.environment == "production" and (
            self.field_encryption_keys is not None or self.blind_index_keys is not None
        ):
            raise ValueError(
                "MYKHAYA_FIELD_ENCRYPTION_KEYS / MYKHAYA_BLIND_INDEX_KEYS are a development/test "
                "fallback only. Production must supply sensitive-field keyrings as mounted files."
            )
        return self

    @model_validator(mode="after")
    def resolve_apple_private_key(self) -> "Settings":
        """Load and validate the Apple signing key from exactly one source.

        The file source is intentionally opt-in. This keeps existing deployments
        startable when Apple sign-in is disabled and the optional secret mount is
        absent, while still failing closed when an operator explicitly configures
        a bad or conflicting key source.
        """
        env_key = (
            self.apple_private_key.get_secret_value().strip() if self.apple_private_key else ""
        )
        key_file = (self.apple_private_key_file or "").strip()
        if env_key and key_file:
            raise ValueError(
                "MYKHAYA_APPLE_PRIVATE_KEY and MYKHAYA_APPLE_PRIVATE_KEY_FILE must not both "
                "be configured"
            )
        if key_file and self.process_role is not None:
            # With a process role the hardened reader applies (SEC-017), and a
            # role not granted the key never opens it: enforce_process_role,
            # which runs last, refuses the setting itself.
            if not grants(self.process_role, "K-10"):
                return self
            env_key = read_secret("MYKHAYA_APPLE_PRIVATE_KEY_FILE", key_file, "pem")
            self.apple_private_key = SecretStr(env_key)
        elif key_file:
            path = Path(key_file)
            try:
                if not path.is_file():
                    raise ValueError("not a regular file")
                file_key = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError, ValueError) as exc:
                raise ValueError(
                    "MYKHAYA_APPLE_PRIVATE_KEY_FILE is missing or inaccessible"
                ) from exc
            env_key = file_key.strip()
            self.apple_private_key = SecretStr(file_key)
        if env_key:
            source = "MYKHAYA_APPLE_PRIVATE_KEY_FILE" if key_file else "MYKHAYA_APPLE_PRIVATE_KEY"
            self._validate_apple_private_key(
                env_key,
                source=source,
            )
        return self

    @staticmethod
    def _validate_apple_private_key(value: str, *, source: str) -> None:
        try:
            key = serialization.load_pem_private_key(value.encode("utf-8"), password=None)
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError(f"{source} must contain an unencrypted P-256 PEM key") from exc
        if not isinstance(key, EllipticCurvePrivateKey) or not isinstance(key.curve, SECP256R1):
            raise ValueError(f"{source} must contain an unencrypted P-256 PEM key")

    @model_validator(mode="after")
    def validate_production_fcm_configuration(self) -> "Settings":
        """Keep production FCM on the production Firebase project.

        FCM is deployment-only configuration. A production process may be
        started with delivery disabled, but it must never be allowed to start
        a configured sender against a DEV project or with an incomplete PEM.
        The values themselves are deliberately never included in the error.
        """
        if self.environment != "production":
            return self

        if self.fcm_project_id and self.fcm_project_id != "mykhaya-prod":
            raise ValueError("MYKHAYA_FCM_PROJECT_ID must be mykhaya-prod in production")

        # SEC-102: only a role granted the FCM key (K-09) is required to hold it.
        if self.fcm_delivery_configured and grants(self.process_role, "K-09"):
            if not (self.fcm_project_id and self.fcm_client_email and self.fcm_private_key):
                raise ValueError(
                    "Production FCM delivery requires project ID, client email, and private key"
                )
            pem = self.fcm_private_key.get_secret_value().replace("\\n", "\n").strip()
            if not (
                pem.startswith("-----BEGIN PRIVATE KEY-----")
                and pem.endswith("-----END PRIVATE KEY-----")
            ):
                raise ValueError("MYKHAYA_FCM_PRIVATE_KEY must contain a PKCS#8 PEM key")

        return self

    @field_validator("cookie_secure")
    @classmethod
    def secure_cookie_in_production(cls, value: bool, info: object) -> bool:
        data = getattr(info, "data", {})
        if data.get("environment") == "production" and not value:
            raise ValueError("MYKHAYA_COOKIE_SECURE must be true in production")
        return value

    @model_validator(mode="after")
    def secure_admin_production_defaults(self) -> "Settings":
        if self.environment == "production":
            if self.cookie_domain is not None:
                raise ValueError(
                    "MYKHAYA_COOKIE_DOMAIN must be unset so cookies remain host-scoped"
                )
            if (
                "admin_allowed_networks" not in self.model_fields_set
                or not self.admin_allowed_networks
            ):
                raise ValueError("MYKHAYA_ADMIN_ALLOWED_NETWORKS is required in production")
            if not self.admin_mfa_required:
                raise ValueError("MYKHAYA_ADMIN_MFA_REQUIRED must be true in production")
        return self

    @model_validator(mode="after")
    def prevent_unidentified_production_release(self) -> "Settings":
        """Never present development metadata as an identified production release."""
        if self.environment == "production" and self.version.strip().casefold() in {
            "",
            "dev",
            "development",
            "unknown",
            "version unavailable",
        }:
            self.version = "Version unavailable"
        return self

    @model_validator(mode="after")
    def secure_shared_development_defaults(self) -> "Settings":
        """Externally reachable development must retain its security defaults."""
        if self.environment == "development":
            public_host = (urlsplit(self.public_web_url).hostname or "").casefold()
            admin_host = (urlsplit(self.admin_url).hostname or "").casefold()
            local_only = public_host in {"localhost", "127.0.0.1"} and admin_host in {
                "localhost",
                "admin.localhost",
            }
            if not self.cookie_secure and not local_only:
                raise ValueError(
                    "MYKHAYA_COOKIE_SECURE may be false only for pure localhost development."
                )
            if not self.admin_mfa_required and not local_only:
                raise ValueError(
                    "MYKHAYA_ADMIN_MFA_REQUIRED may be false only for pure localhost development."
                )
        return self

    @model_validator(mode="after")
    def reject_placeholder_production_email_configuration(self) -> "Settings":
        """Only fires once email is actually turned on
        (MYKHAYA_EMAIL_DELIVERY_CONFIGURED=true) — an unconfigured production
        deployment isn't lying about its mail setup, it just hasn't set one up
        yet. Once configured, catches exactly the values this repo ships as
        development-only defaults (Mailpit's service name, the .local
        placeholder domain) so a production deployment can't silently inherit
        them by omission — a real SMTP relay's own hostname/domain will never
        collide with these."""
        if self.environment != "production" or not self.email_delivery_configured:
            return self
        host = self.smtp_host.strip().lower()
        if host in {"mailpit", "localhost", "127.0.0.1", ""} or host.endswith(".local"):
            raise ValueError(
                f"MYKHAYA_SMTP_HOST ({self.smtp_host!r}) looks like a development-only "
                "value and must not be used in production."
            )
        from_email = parseaddr(self.email_from)[1].lower()
        if not from_email or from_email.endswith("@mykhaya.local"):
            raise ValueError(
                f"MYKHAYA_EMAIL_FROM ({self.email_from!r}) must be a real, deliverable "
                "MyKhaya-owned address in production, not the mykhaya.local placeholder."
            )
        return self

    @model_validator(mode="after")
    def validate_stripe_configuration(self) -> "Settings":
        """MYKHAYA_STRIPE_BILLING_CONFIGURED=true is an explicit assertion that
        every piece Stripe billing needs is present — a half-configured
        deployment (flag on, one Price ID missing) fails startup loudly here
        rather than silently misbehaving the first time a Home tries to check
        out. Unconfigured (the default) is a fully supported, valid state:
        Free and Complimentary Homes work with no Stripe setup at all.
        """
        if not self.stripe_billing_configured:
            if self.stripe_billing_acquisition_enabled:
                raise ValueError(
                    "MYKHAYA_STRIPE_BILLING_ACQUISITION_ENABLED is true but "
                    "MYKHAYA_STRIPE_BILLING_CONFIGURED is false — billing must be fully "
                    "configured before new paid acquisition can be enabled."
                )
            return self
        # SEC-102: a credential is required only of a role granted it (always,
        # with MYKHAYA_PROCESS_ROLE unset). The scheduler states the webhook
        # secret's presence with MYKHAYA_STRIPE_WEBHOOK_SECRET_PRESENT (SEC-101).
        required: list[tuple[str, object]] = []
        if grants(self.process_role, "K-12"):
            required.append(("MYKHAYA_STRIPE_SECRET_KEY", self.stripe_secret_key))
        if grants(self.process_role, "K-13"):
            required.append(("MYKHAYA_STRIPE_WEBHOOK_SECRET", self.stripe_webhook_secret))
        elif self.process_role == "scheduler":
            required.append(
                ("MYKHAYA_STRIPE_WEBHOOK_SECRET_PRESENT", self.stripe_webhook_secret_present)
            )
        missing = [
            name
            for name, value in (
                *required,
                ("MYKHAYA_STRIPE_FAMILY_MONTHLY_PRICE_ID", self.stripe_family_monthly_price_id),
                ("MYKHAYA_STRIPE_FAMILY_ANNUAL_PRICE_ID", self.stripe_family_annual_price_id),
            )
            if not value
        ]
        if self.stripe_ultimate_acquisition_enabled:
            missing.extend(
                name
                for name, value in (
                    (
                        "MYKHAYA_STRIPE_ULTIMATE_MONTHLY_PRICE_ID",
                        self.stripe_ultimate_monthly_price_id,
                    ),
                    (
                        "MYKHAYA_STRIPE_ULTIMATE_ANNUAL_PRICE_ID",
                        self.stripe_ultimate_annual_price_id,
                    ),
                )
                if not value
            )
        if missing:
            raise ValueError(
                "MYKHAYA_STRIPE_BILLING_CONFIGURED is true but required settings are "
                f"missing: {', '.join(missing)}."
            )
        if self.stripe_secret_key is None and not grants(self.process_role, "K-12"):
            return self
        secret_value = self.stripe_secret_key.get_secret_value() if self.stripe_secret_key else ""
        is_live_key = secret_value.startswith("sk_live_")
        is_test_key = secret_value.startswith("sk_test_")
        if not is_live_key and not is_test_key:
            raise ValueError(
                "MYKHAYA_STRIPE_SECRET_KEY does not look like a Stripe secret key "
                "(expected it to start with sk_test_ or sk_live_)."
            )
        # Phase 3 is test-mode only (see docs/operations/dev-deployment.md#stripe-sandbox) —
        # a live key anywhere outside production is almost certainly a mistake, and a test
        # key in production would silently take no real payments. Both directions are
        # rejected rather than just the production one, since "wrong environment" is the
        # actual risk, not "which specific environment".
        if self.environment == "production" and is_test_key:
            raise ValueError(
                "MYKHAYA_STRIPE_SECRET_KEY is a test-mode key (sk_test_...) but "
                "MYKHAYA_ENVIRONMENT is production. Live billing is out of scope for this "
                "phase — see docs/operations/dev-deployment.md#stripe-sandbox."
            )
        if self.environment != "production" and is_live_key:
            raise ValueError(
                "MYKHAYA_STRIPE_SECRET_KEY is a live-mode key (sk_live_...) but "
                f"MYKHAYA_ENVIRONMENT is {self.environment!r}. Live Stripe keys must never "
                "be used outside production."
            )
        return self

    @model_validator(mode="after")
    def validate_admin_and_status_url_configuration(self) -> "Settings":
        """Catches exactly the class of bug found during Control Centre MFA
        verification: MYKHAYA_ADMIN_URL/MYKHAYA_STATUS_URL silently drifting
        out of sync with MYKHAYA_TRUSTED_HOSTS/MYKHAYA_CORS_ORIGINS (or just
        being malformed), which doesn't break startup at all — it just makes
        every admin request fail with an opaque 400/403 at request time. This
        fails at startup instead, with a message that names the actual
        mismatch, rather than a browser network tab.

        Skipped in the `test` environment: the isolated test pipeline uses its
        own minimal, deliberately narrow settings and doesn't exercise the
        admin/status subdomains through this config-driven path.
        """
        if self.environment == "test":
            return self

        for field_name, url in (
            ("admin_url", self.admin_url),
            ("status_url", self.status_url),
            ("public_web_url", self.public_web_url),
            ("native_api_url", self.native_api_url),
        ):
            if not is_valid_http_url(url):
                raise ValueError(
                    f"MYKHAYA_{field_name.upper()} ({url!r}) is not a valid http(s) URL."
                )
            parts = urlsplit(url)
            assert parts.hostname is not None  # guaranteed by is_valid_http_url above
            if self.environment == "production" and parts.scheme != "https":
                raise ValueError(
                    f"MYKHAYA_{field_name.upper()} must use https in production "
                    f"(got {url!r}) — WebAuthn and secure cookies both depend on it."
                )
            hostname = parts.hostname.casefold()
            if not any(hostname == host.casefold() for host in self.trusted_hosts):
                raise ValueError(
                    f"MYKHAYA_{field_name.upper()}'s host ({parts.hostname!r}) is not listed in "
                    f"MYKHAYA_TRUSTED_HOSTS {self.trusted_hosts!r} — every request to it would "
                    "be rejected by TrustedHostMiddleware. Add it to MYKHAYA_TRUSTED_HOSTS."
                )

        admin_origin = self.admin_webauthn_origin
        if not any(admin_origin.casefold() == origin.casefold() for origin in self.cors_origins):
            raise ValueError(
                f"MYKHAYA_ADMIN_URL's origin ({admin_origin!r}) is not listed in "
                f"MYKHAYA_CORS_ORIGINS {self.cors_origins!r} — every mutating Control Centre "
                "request would be rejected as a disallowed origin. Add it to MYKHAYA_CORS_ORIGINS."
            )
        return self

    @property
    def admin_webauthn_rp_id(self) -> str:
        """WebAuthn Relying Party ID — the registrable domain passkeys are bound
        to. Derived from admin_url (the Control Centre's own origin), never
        hardcoded, so a self-hosted deployment's actual domain is always used."""
        return urlsplit(self.admin_url).hostname or "localhost"

    @property
    def admin_webauthn_origin(self) -> str:
        """WebAuthn expects the exact scheme+host+port the browser used — unlike
        the RP ID, this is the full origin, not just the hostname."""
        parts = urlsplit(self.admin_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def family_webauthn_rp_id(self) -> str:
        """The family app's RP ID, derived from the public web origin."""
        return urlsplit(self.public_web_url).hostname or "localhost"

    @property
    def family_webauthn_origin(self) -> str:
        """Exact browser origin used by the family web/PWA ceremony."""
        parts = urlsplit(self.public_web_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def dvla_environment_label(self) -> str | None:
        """Friendly PCC label for `dvla_environment` — never the raw internal
        enum value (PCC must never show "uat"/"production" verbatim)."""
        if self.dvla_environment is None:
            return None
        return {"uat": "UAT", "production": "Production"}[self.dvla_environment]

    @property
    def dvla_active_endpoint(self) -> str | None:
        """The endpoint for the selected `dvla_environment`, or None if no
        environment is selected. Deliberately does not fall back to the other
        environment's endpoint under any circumstance."""
        if self.dvla_environment == "uat":
            return self.dvla_uat_endpoint or None
        if self.dvla_environment == "production":
            return self.dvla_production_endpoint or None
        return None

    @property
    def dvla_active_api_key(self) -> SecretStr | None:
        """The API key for the selected `dvla_environment`, or None if no
        environment is selected or that environment's key is unset/blank.
        Never falls back to the other environment's key."""
        if self.dvla_environment == "uat":
            return self.dvla_uat_api_key if self.dvla_uat_api_key else None
        if self.dvla_environment == "production":
            return self.dvla_production_api_key if self.dvla_production_api_key else None
        return None

    @property
    def dvla_configured(self) -> bool:
        """True only when an environment is selected and that environment's
        endpoint and API key are both present. An unset environment, or a
        selected environment missing either value, is "Not configured" — the
        provider must never guess or partially operate.

        Under MYKHAYA_PROCESS_ROLE=scheduler the key is not held: its presence
        comes from MYKHAYA_DVLA_API_KEY_PRESENT (SEC-101), with the same outcome."""
        if self.process_role == "scheduler":
            return bool(self.dvla_active_endpoint) and bool(self.dvla_api_key_present)
        return bool(self.dvla_active_endpoint) and self.dvla_active_api_key is not None

    @property
    def dvsa_environment_label(self) -> str | None:
        if self.dvsa_environment is None:
            return None
        return {"development": "Development", "production": "Production"}[self.dvsa_environment]

    @property
    def dvsa_configured(self) -> bool:
        """Every credential present. Never partially operates.

        Under MYKHAYA_PROCESS_ROLE=scheduler the credentials are not held:
        MYKHAYA_DVSA_CREDENTIALS_PRESENT states that all three are configured (SEC-101)."""
        if self.process_role == "scheduler":
            return bool(self.dvsa_token_url) and bool(self.dvsa_credentials_present)
        return bool(
            self.dvsa_token_url
            and self.dvsa_client_id
            and self.dvsa_client_secret
            and self.dvsa_api_key
        )

    @field_validator("process_role", mode="before")
    @classmethod
    def blank_process_role_means_unset(cls, value: object) -> object:
        return normalise_role(value)

    @model_validator(mode="after")
    def validate_database_credentials(self) -> "Settings":
        """SEC-086a: with MYKHAYA_DATABASE_PASSWORD_FILE set, the URL must be
        password-free. D-WP4-01: production requires an explicitly configured
        URL and refuses placeholder passwords; development and test keep the
        default, and a legacy password-bearing URL is otherwise unchanged."""
        problems = database_credential_problems(self.database_url, self.database_password)
        if self.environment == "production":
            problems += production_database_problems(
                self.database_url,
                explicit="database_url" in self.model_fields_set,
                password=self.database_password,
            )
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def database_connect_url(self) -> URL:
        """The URL object the engine connects with (mykhaya.db_credentials)."""
        return connection_url(self.database_url, self.database_password)

    @model_validator(mode="after")
    def enforce_process_role(self) -> "Settings":
        """MK-SEC-001 SEC-102/SEC-103: with MYKHAYA_PROCESS_ROLE set, the
        credentials this process holds must follow the §6.3 matrix. Defined
        last so every other validator (including *_FILE resolution) has run.
        Errors name variables and credential identifiers, never values."""
        role = self.process_role
        if role is None:
            return self
        if role == "migrate":
            raise ProcessRoleError(
                "MYKHAYA_PROCESS_ROLE=migrate: the migrator must not load the application "
                "Settings (it uses MigrationSettings and holds no application key)"
            )
        values = {name: getattr(self, name) for name in type(self).model_fields}
        if role == "test":
            raise_if_problems(role, synthetic_role_violations(values))
            return self
        problems = application_role_violations(
            role,
            values,
            database_url=self.database_url,
            database_url_explicit="database_url" in self.model_fields_set,
            database_password_present=self.database_password is not None,
        )
        if role == "scheduler":
            problems.extend(scheduler_presence_problems(values))
        elif role in ("api", "cli"):
            problems.extend(api_presence_problems(values))
        raise_if_problems(role, problems)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_migration_settings() -> MigrationSettings:
    return MigrationSettings()
