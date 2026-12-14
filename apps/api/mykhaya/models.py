import secrets
import uuid
from datetime import date, datetime, time
from datetime import time as clock_time
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm import relationship as orm_relationship

from mykhaya.colour_palette import DEFAULT_LABEL_COLOUR_HEX, ColourToken
from mykhaya.db_base import Base
from mykhaya.ids import uuid7

# Duplicated from mykhaya.security._HOME_CODE_ALPHABET deliberately: security.py
# imports models for its User/Session lookups, so models.py cannot import back from
# it without a circular import. This is only a Python-side ORM default (a safety net
# for direct Group(...) construction, e.g. in tests) — the real, uniqueness-checked
# code generation for the API-facing create-Home flow lives in
# mykhaya.routers.groups._unique_home_code / mykhaya.security.generate_home_code.
_HOME_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _default_child_login_code() -> str:
    return "".join(secrets.choice(_HOME_CODE_ALPHABET) for _ in range(8))


class RecurrencePattern(StrEnum):
    none = "none"
    daily = "daily"
    weekly = "weekly"
    monthly = "monthly"
    yearly = "yearly"
    weekdays = "weekdays"


class Role(StrEnum):
    owner = "owner"
    administrator = "administrator"
    adult_member = "adult_member"
    member = "member"
    guest = "guest"


class HouseholdRelationship(StrEnum):
    home_admin = "home_admin"
    partner = "partner"
    # A genuine adult household member who isn't the Home Admin's partner —
    # an older child living at home, a housemate, a sibling, another adult
    # relative. Reuses Partner's default PermissionProfile/Role (see
    # household_permissions.default_profile/legacy_role) since relationship
    # only describes *who someone is*; what they can do stays governed by
    # permission_profile/permission_overrides, same as every other
    # relationship. Deliberately its own enum value, not merged into
    # partner — see migration 0038_household_adult.
    adult = "adult"
    child = "child"
    extended_family = "extended_family"
    friend = "friend"
    review_required = "review_required"


class PermissionProfile(StrEnum):
    home_admin = "home_admin"
    standard_partner = "standard_partner"
    child_restricted = "child_restricted"
    explicit_sharing = "explicit_sharing"
    review_required = "review_required"


class ChildAgeBand(StrEnum):
    under_13 = "under_13"
    age_13_15 = "13_to_15"
    age_16_17 = "16_to_17"


class ChildTransitionStatus(StrEnum):
    child = "child"
    review_due = "review_due"
    converted = "converted"


class TokenPurpose(StrEnum):
    verify_email = "verify_email"
    reset_password = "reset_password"
    setup_password = "setup_password"


class ExternalIdentityProvider(StrEnum):
    """External identity providers supported by the provider-neutral identity layer.

    The provider subject, not the provider email address, is the stable identity
    supplied by the provider.  Sign-in and linking ceremonies are deliberately
    implemented in later phases.
    """

    apple = "apple"
    google = "google"


class LocationMode(StrEnum):
    """A recurring occurrence's location relative to its series (Location
    Services, approved decision D-8)."""

    inherit = "inherit"
    # Named `replacement` (value "replace"): a StrEnum member called
    # `replace` would shadow str.replace.
    replacement = "replace"
    clear = "clear"


class CalendarSharePermission(StrEnum):
    view = "view"
    manage = "manage"


class CalendarShareStatus(StrEnum):
    # A non-admin, non-owner Home member requested this share; a Home Admin
    # (or, for a Personal Calendar, its owner — see CalendarShare's
    # docstring) must approve before any invitation is sent.
    pending_admin_approval = "pending_admin_approval"
    # Approved (or Home-Admin/owner-initiated, where approval is implicit) —
    # an invitation has been sent and awaits the recipient's decision.
    pending_recipient = "pending_recipient"
    accepted = "accepted"
    declined = "declined"
    revoked = "revoked"


class SessionKind(StrEnum):
    """What kind of principal a Session authenticates — never inferred from the
    User row itself (a managed Child has a perfectly normal User row; the
    session is what marks it as restricted). See docs on managed Child sign-in."""

    adult = "adult"
    managed_child = "managed_child"


class UserMfaMethod(StrEnum):
    totp = "totp"
    email = "email"


class ConsumerMfaPolicy(StrEnum):
    inherit = "inherit"
    optional = "optional"
    required = "required"


class HolidaySyncStatus(StrEnum):
    healthy = "healthy"
    warning = "warning"
    failed = "failed"


class CalendarHighlightKind(StrEnum):
    holiday = "holiday"
    birthday = "birthday"


class PlatformRole(StrEnum):
    owner = "platform_owner"
    administrator = "platform_administrator"
    support = "support_operator"
    security = "security_operator"
    readonly = "read_only_operator"


class PlatformSessionStatus(StrEnum):
    """Where a PlatformSession sits in the MFA login flow — never inferred from
    PlatformAdministrator.mfa_enrolled alone, since that would let a session
    minted before an MFA policy change silently keep full access. See
    mykhaya.platform_security.platform_context and the login endpoint."""

    # Password verified, second factor verified (or none was required) — full
    # Control Centre access, subject to the normal role/step-up checks.
    full = "full"
    # Password verified, administrator has an enrolled second factor that has not
    # yet been presented this login. Can only reach the MFA-verification
    # endpoints and logout.
    pending_mfa = "pending_mfa"
    # Password verified, admin_mfa_required policy applies to this administrator
    # and they have no enrolled second factor yet. Can only reach MFA-enrollment
    # endpoints and logout — never ordinary Control Centre routes.
    mfa_setup_required = "mfa_setup_required"


class ServiceState(StrEnum):
    operational = "operational"
    degraded = "degraded_performance"
    partial_outage = "partial_outage"
    major_outage = "major_outage"
    maintenance = "maintenance"


class FeatureKey(StrEnum):
    calendar = "calendar"
    tasks = "tasks"
    shopping = "shopping"
    meals = "meals"
    plans = "plans"
    wish_lists = "wish_lists"
    notifications = "notifications"
    external_sharing = "external_sharing"
    nudges = "nudges"
    budget = "budget"
    support = "support"
    driveway = "driveway"
    # Personal app themes: a per-person capability gated globally only (see
    # module_registry and mykhaya.themes), never by a Home override.
    app_themes = "app_themes"
    # Location Services search for the Calendar location field
    # (docs/architecture/location-services.md). A Calendar capability.
    location_search = "location_search"


class SupportTicketType(StrEnum):
    bug = "bug"
    support = "support"
    feedback = "feedback"


class SupportTicketStatus(StrEnum):
    open = "open"
    in_progress = "in_progress"
    waiting_for_user = "waiting_for_user"
    resolved = "resolved"
    closed = "closed"


class SupportTicketPriority(StrEnum):
    normal = "normal"
    elevated = "elevated"
    blocking = "blocking"


class SupportTicketSource(StrEnum):
    ios = "ios"
    android = "android"
    web = "web"
    desktop_web = "desktop_web"


class SupportTicketAppArea(StrEnum):
    """Deliberately its own enum, not hard-coded string literals scattered
    across schemas/routers/frontend — a new module registering a new app
    area only ever means adding one value here (and to the frontend's
    mirrored list, same as WidgetEvent/CalendarLayout's hand-mirrored-TS
    convention elsewhere in this codebase)."""

    home = "home"
    calendar = "calendar"
    family = "family"
    nudges = "nudges"
    lists = "lists"
    meals = "meals"
    budget = "budget"
    account = "account"
    notifications = "notifications"
    more = "more"
    other = "other"


class SupportMessageVisibility(StrEnum):
    # Shown to the ticket's own requester — the only visibility a consumer
    # route can ever read or write (see schemas.SupportTicketMessageCreate,
    # which has no visibility field, and routers.support's message list,
    # which filters this value unconditionally).
    requester = "requester"
    # Admin-only internal note. Modelled now for structural completeness
    # (PHASE 2A instructions) but no consumer-facing route can create or
    # read a message at this visibility — see routers.support.
    internal = "internal"


class ProductUsagePlatform(StrEnum):
    web = "web"
    ios = "ios"
    android = "android"


class ProductUsageModule(StrEnum):
    app = "app"
    calendar = "calendar"
    nudges = "nudges"
    lists = "lists"
    meals = "meals"
    notifications = "notifications"
    family = "family"
    home = "home"
    settings = "settings"


class ProductUsageEventName(StrEnum):
    app_open = "app_open"
    calendar_viewed = "calendar_viewed"
    calendar_event_created = "calendar_event_created"
    nudges_viewed = "nudges_viewed"
    nudge_completed = "nudge_completed"
    lists_viewed = "lists_viewed"
    list_created = "list_created"
    list_item_completed = "list_item_completed"
    meal_plan_viewed = "meal_plan_viewed"
    meal_added = "meal_added"
    notification_opened = "notification_opened"
    home_viewed = "home_viewed"
    family_viewed = "family_viewed"


class UuidTimeMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class User(UuidTimeMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        # Format only: membership in the ISO dataset is checked by the API
        # (mykhaya.countries), so a future change to the list never breaks a
        # stored row. Migration 0143_user_country_code.
        CheckConstraint(
            "country_code IS NULL OR country_code ~ '^[A-Z]{2}$'",
            name="ck_users_country_code_format",
        ),
    )
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Retired/hidden lifecycle state, distinct from a Disabled (suspended_at
    # set, archived_at NULL) account — see mykhaya.routers.platform.
    # archive_user/restore_user. Always paired with is_active=False; never
    # set while is_active=True (enforced in the archive/restore/reactivate
    # endpoints, not the schema).
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Slice 5B — distinct from archived_at. Archive is reversible (Restore
    # clears it); anonymisation is permanent (Restore refuses once this is
    # set — see routers.platform.restore_user/anonymise_user). Always
    # implies archived_at is also set and is_active=False, but not the
    # reverse: an Archived user is not necessarily anonymised.
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_policy: Mapped[ConsumerMfaPolicy] = mapped_column(
        Enum(ConsumerMfaPolicy, name="consumer_mfa_policy"),
        default=ConsumerMfaPolicy.inherit,
        server_default=ConsumerMfaPolicy.inherit.value,
    )
    mfa_allowed_methods: Mapped[list[str] | None] = mapped_column(JSON)
    # A nullable preference is deliberately separate from policy: it is only
    # honoured when the method remains allowed and usable for this user.
    preferred_mfa_method: Mapped[str | None] = mapped_column(String(10), nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(100))
    birth_month: Mapped[int | None] = mapped_column(Integer)
    birth_day: Mapped[int | None] = mapped_column(Integer)
    birth_year: Mapped[int | None] = mapped_column(Integer)
    # Personal Country or region preference: an ISO 3166-1 alpha-2 code, or
    # NULL (not set). Belongs to the person, not to any Home; optional and
    # never inferred. Location search's default country is its only consumer
    # (docs/architecture/location-services.md §21.15). Not set for managed
    # Child accounts.
    country_code: Mapped[str | None] = mapped_column(String(2))
    # When the person dismissed the one-time "add your country or region"
    # reminder (D-28 as amended). NULL = not dismissed. UX state only.
    country_reminder_dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A new random UUID per upload, not the user's id — a fresh, unpredictable filename
    # each time so a changed avatar naturally invalidates any cached/versioned URL.
    # Never the client-supplied filename. The actual image bytes live on disk under the
    # avatar storage directory (mykhaya/avatars/), never in the database.
    avatar_key: Mapped[str | None] = mapped_column(String(64))
    avatar_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    memberships: Mapped[list["Membership"]] = orm_relationship(back_populates="user")
    external_identities: Mapped[list["ExternalIdentity"]] = orm_relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    mfa_methods: Mapped[list["UserMfaMethodRecord"]] = orm_relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class AuthIdentity(UuidTimeMixin, Base):
    __tablename__ = "auth_identities"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    password_hash: Mapped[str] = mapped_column(Text)
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserMfaMethodRecord(UuidTimeMixin, Base):
    """Explicitly enrolled consumer MFA methods.

    TOTP material is encrypted with the application secret and is never exposed
    through a response. Email is represented as an enrolled method only after a
    successful challenge.
    """

    __tablename__ = "user_mfa_methods"
    __table_args__ = (
        UniqueConstraint("user_id", "method", name="uq_user_mfa_method"),
        Index("ix_user_mfa_methods_user_active", "user_id", "enabled"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    method: Mapped[UserMfaMethod] = mapped_column(
        Enum(UserMfaMethod, name="user_mfa_method"), nullable=False
    )
    encrypted_secret: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = orm_relationship(back_populates="mfa_methods")


class MfaEmailChallenge(UuidTimeMixin, Base):
    """Hashed, bounded, single-use email MFA challenge state."""

    __tablename__ = "mfa_email_challenges"
    __table_args__ = (
        Index("ix_mfa_email_challenges_transaction", "transaction_reference_hash"),
        Index("ix_mfa_email_challenges_user_created", "user_id", "created_at"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    transaction_reference_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExternalIdentity(UuidTimeMixin, Base):
    """A provider identity linked to one canonical MyKhaya user.

    ``provider_email`` is informational provider metadata only.  It is nullable
    because Apple may withhold it after the first authorisation and may provide a
    private-relay address.  It is never part of the identity key or used for
    implicit account linking.
    """

    __tablename__ = "external_identities"
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_subject", name="uq_external_identity_provider_subject"
        ),
        Index("ix_external_identities_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[ExternalIdentityProvider] = mapped_column(
        Enum(ExternalIdentityProvider, name="external_identity_provider"), nullable=False
    )
    provider_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    provider_email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = orm_relationship(back_populates="external_identities")


class TrustedDevice(UuidTimeMixin, Base):
    """A long-lived, independently revocable family-app device credential.

    The raw credential is issued only in the HttpOnly cookie and is never stored;
    token_hash is the HMAC digest used for lookup. Platform-admin sessions do not
    use this table.
    """

    __tablename__ = "trusted_devices"
    __table_args__ = (
        Index("ix_trusted_devices_user_active", "user_id", "revoked_at", "expires_at"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[SessionKind] = mapped_column(
        Enum(SessionKind, name="session_kind"),
        default=SessionKind.adult,
        server_default=SessionKind.adult.value,
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device_name: Mapped[str] = mapped_column(String(120), default="MyKhaya device")
    platform: Mapped[str] = mapped_column(String(80), default="Unknown platform")
    user_agent: Mapped[str] = mapped_column(String(300), default="Unknown device")
    ip_created: Mapped[str | None] = mapped_column(String(80))
    ip_last_seen: Mapped[str | None] = mapped_column(String(80))


class Session(UuidTimeMixin, Base):
    __tablename__ = "sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    trusted_device_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trusted_devices.id", ondelete="SET NULL"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Set only by a password/passkey ceremony (never by silent trusted-device
    # renewal), so sensitive security actions can require fresh authentication.
    fresh_auth_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(String(300), default="Unknown device")
    ip_prefix: Mapped[str | None] = mapped_column(String(80))
    # Set once at issuance from the credential path that authenticated it (adult
    # email/password vs managed Child username/PIN) — never inferred from the User
    # row, so a route can never accidentally treat a managed Child session as an
    # ordinary adult's just because the underlying User looks normal.
    kind: Mapped[SessionKind] = mapped_column(
        Enum(SessionKind, name="session_kind"),
        default=SessionKind.adult,
        server_default=SessionKind.adult.value,
    )


class ActionToken(UuidTimeMixin, Base):
    __tablename__ = "action_tokens"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[TokenPurpose] = mapped_column(Enum(TokenPurpose, name="token_purpose"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Group(UuidTimeMixin, Base):
    __tablename__ = "groups"
    __table_args__ = (
        Index(
            "uq_groups_created_by_onboarding_key",
            "created_by",
            "onboarding_key",
            unique=True,
            postgresql_where=text("onboarding_key IS NOT NULL"),
        ),
    )
    name: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Present only for the consumer onboarding create flow. Ordinary Home
    # creation deliberately leaves this NULL so legitimate multi-Home use is
    # unaffected. The unique index makes retries for one onboarding journey
    # converge on one Home, while the transaction lock in the route closes the
    # concurrent-request gap before the row is created.
    onboarding_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Same Disabled-vs-Archived distinction as User.archived_at — see
    # mykhaya.routers.platform.archive_home/restore_home.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_policy: Mapped[ConsumerMfaPolicy] = mapped_column(
        Enum(ConsumerMfaPolicy, name="consumer_mfa_policy", create_type=False),
        default=ConsumerMfaPolicy.inherit,
        server_default=ConsumerMfaPolicy.inherit.value,
    )
    mfa_allowed_methods: Mapped[list[str] | None] = mapped_column(JSON)
    # A short, random, non-sequential code — never the Home name or id — that a
    # managed Child types in alongside their username/PIN to identify which Home
    # they belong to at sign-in, without exposing membership or enumerating real
    # Homes. Visible to any existing member of the Home (the same trust boundary
    # as member_count etc.), not a secret in itself; brute-forcing it still has to
    # clear the child-login rate limits same as the username/PIN. See
    # mykhaya.security.generate_home_code.
    child_login_code: Mapped[str] = mapped_column(
        String(10), unique=True, index=True, default=_default_child_login_code
    )
    # The adult-facing "Home join code" (Part 2 of the membership/lifecycle
    # work) — deliberately a *separate* code from child_login_code above,
    # not a reuse of it: this one is capability-bearing (possession lets a
    # stranger submit a join request an Admin must approve), whereas
    # child_login_code is not a secret at all. Looked up via join_code_hash
    # (an HMAC digest — see mykhaya.security.hash_secret, the same pattern
    # Invitation.token_hash already uses) so the raw code is never
    # recoverable by reading the database. join_code_encrypted holds the
    # same raw code again, but reversibly (mykhaya.secrets_crypto, the
    # existing PCC-secret-at-rest mechanism) — needed only so a Home Admin
    # can re-view/re-share a code they generated earlier without forcing a
    # regenerate every time, something a one-way hash alone can't support.
    # NULL until a Home Admin first generates one.
    join_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    join_code_encrypted: Mapped[str | None] = mapped_column(Text)
    join_code_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    memberships: Mapped[list["Membership"]] = orm_relationship(back_populates="group")


class ManagedDemoType(StrEnum):
    apple_review = "apple_review"
    demo = "demo"
    qa_test = "qa_test"
    free_demo = "free_demo"
    # Complimentary Ultimate access plus the Family showcase and the
    # Ultimate-only module showcase — see mykhaya.showcase.
    ultimate_demo = "ultimate_demo"


class ManagedDemoStatus(StrEnum):
    enabled = "enabled"
    disabled = "disabled"
    expired = "expired"


class ManagedDemoHome(UuidTimeMixin, Base):
    """PCC-owned identity for an explicitly provisioned non-customer Home."""

    __tablename__ = "managed_demo_homes"
    __table_args__ = (UniqueConstraint("fixture_key", name="uq_managed_demo_fixture_key"),)
    fixture_key: Mapped[str] = mapped_column(String(80), index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    fixture_type: Mapped[ManagedDemoType] = mapped_column(
        Enum(ManagedDemoType, name="managed_demo_type")
    )
    home_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), unique=True, index=True
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), unique=True, index=True
    )
    status: Mapped[ManagedDemoStatus] = mapped_column(
        Enum(ManagedDemoStatus, name="managed_demo_status"),
        default=ManagedDemoStatus.enabled,
        server_default=ManagedDemoStatus.enabled.value,
    )
    template_version: Mapped[str] = mapped_column(String(40), default="1", server_default="1")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Showcase templates only (demo, ultimate_demo — see mykhaya.showcase).
    # False for every legacy fixture and for a deliberately clean showcase
    # Home; a reset always restores whichever state the Home was created in.
    showcase_populated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # "rolling" dates content relative to the day it was (re)seeded;
    # "pinned" reseeds against showcase_reference_date so screenshot sessions
    # see identical content. NULL for fixtures that are not showcases.
    showcase_date_mode: Mapped[str | None] = mapped_column(String(10))
    showcase_reference_date: Mapped[date | None] = mapped_column(Date)


class Membership(UuidTimeMixin, Base):
    __tablename__ = "group_memberships"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_membership_group_user"),
        Index("ix_membership_group_role", "group_id", "role"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[Role] = mapped_column(Enum(Role, name="membership_role"))
    relationship: Mapped[HouseholdRelationship] = mapped_column(
        Enum(HouseholdRelationship, name="household_relationship"),
        default=HouseholdRelationship.review_required,
    )
    permission_profile: Mapped[PermissionProfile] = mapped_column(
        Enum(PermissionProfile, name="permission_profile"),
        default=PermissionProfile.review_required,
    )
    permission_overrides: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    shared_resources: Mapped[list[str]] = mapped_column(JSON, default=list)
    # NULL marks a membership created before explicit Family sponsorship was
    # introduced. Those legacy members retain the old Home-level Family view
    # while new invite/join flows persist an explicit yes/no decision.
    family_sponsorship_decided: Mapped[bool | None] = mapped_column(Boolean)
    # Assigned once at creation via mykhaya.member_colours.assign_member_colour,
    # editable afterwards by the person themselves or a Home Admin. A palette
    # token, never a raw hex value — see mykhaya.colour_palette. Household-scoped,
    # not global: the same person can hold a different colour in a different
    # home. See docs/design/visual-identity.md.
    colour: Mapped[ColourToken | None] = mapped_column(Enum(ColourToken, name="colour_token"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    group: Mapped[Group] = orm_relationship(back_populates="memberships")
    user: Mapped[User] = orm_relationship(back_populates="memberships")


class HomeCalendar(UuidTimeMixin, Base):
    __tablename__ = "home_calendars"
    # Partial unique index, not a plain UniqueConstraint: exactly one primary
    # calendar per Home is still enforced, but any number of secondary
    # (is_primary=False) calendars is now allowed — see migration
    # 0022_multi_calendar_entitlement and
    # docs/architecture/commercial-entitlements.md#calendar-as-proof-of-architecture.
    __table_args__ = (
        Index(
            "ix_home_calendar_one_primary_per_group",
            "group_id",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
        # One Personal Calendar per member per Home. A plain (not partial)
        # UniqueConstraint is correct here: SQL treats NULLs as distinct from
        # each other, so shared calendars (owner_user_id IS NULL) are never
        # constrained by this — only the personal ones are. See migration
        # 0028_personal_calendars.
        UniqueConstraint("group_id", "owner_user_id", name="uq_home_calendar_owner"),
        # Defence in depth alongside the Pydantic-level HexColour validator
        # (mykhaya.colour_palette.normalise_calendar_colour) — belt-and-braces
        # so a row can never end up with a non-hex value regardless of how
        # it's written. See migration 0045_calendar_colour_hex.
        CheckConstraint("color ~ '^#[0-9A-Fa-f]{6}$'", name="ck_home_calendar_colour_hex"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80), default="Home Calendar")
    timezone: Mapped[str] = mapped_column(String(100), default="Europe/London")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # NULL = a shared/Home calendar (existing behaviour: entitlement-gated,
    # managed at /calendar/calendars, visible per the normal
    # calendar_view/calendar_view_all rules). Non-NULL = this member's
    # private Personal Calendar — the structural privacy boundary itself;
    # never entitlement-gated, and its events are visible/writable only to
    # this user regardless of calendar_view_all (see
    # routers.calendar's personal-calendar guards and
    # notifications.visibility.can_view_event). Deliberately a real column,
    # not inferred from `name` — see docs/security/threat-model.md on why
    # privacy must never be represented by display text.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # The colour events on this calendar render with when they carry no
    # CalendarEventLabel (label_id IS NULL) — a category's own colour still
    # always takes precedence when one is assigned (see routers.calendar's
    # _occurrence). A real hex value (e.g. "#3F7A5C"), not a palette token —
    # see mykhaya.colour_palette.HexColour — so a custom colour never has to
    # correspond to a predefined identifier. Same shape/validation and the
    # same default ("teal", as hex) as CalendarEventLabel.color, so this is a
    # pure enhancement: an uncategorised event's rendered colour is unchanged
    # until someone deliberately customises it. User-editable (see
    # update_calendar); the calendar's `name` deliberately is not — see
    # migrations 0029_home_calendar_colour and 0045_calendar_colour_hex.
    color: Mapped[str] = mapped_column(
        String(7),
        default=DEFAULT_LABEL_COLOUR_HEX,
        server_default=DEFAULT_LABEL_COLOUR_HEX,
    )


class CalendarEventLabel(UuidTimeMixin, Base):
    __tablename__ = "calendar_event_labels"
    __table_args__ = (
        UniqueConstraint("group_id", "name", name="uq_event_label_group_name"),
        Index("ix_event_label_group_sort", "group_id", "sort_order"),
        # Defence in depth alongside the Pydantic-level HexColour validator
        # (mykhaya.colour_palette.normalise_calendar_colour). See migration
        # 0045_calendar_colour_hex.
        CheckConstraint("color ~ '^#[0-9A-Fa-f]{6}$'", name="ck_event_label_colour_hex"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(40))
    # A real hex value (e.g. "#3F7A5C"), not a palette token — see
    # mykhaya.colour_palette.HexColour. Presets shown in the picker still come
    # from the shared palette (mykhaya.colour_palette.PALETTE_HEX), but a
    # custom colour never has to correspond to one of them. This is the
    # calendar/category identity colour: event bars are coloured by their
    # label, not by who created them. See docs/design/visual-identity.md.
    color: Mapped[str] = mapped_column(
        String(7),
        default=DEFAULT_LABEL_COLOUR_HEX,
        server_default=DEFAULT_LABEL_COLOUR_HEX,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sort_order: Mapped[int] = mapped_column(Integer, default=100, server_default="100")


class CalendarEvent(UuidTimeMixin, Base):
    __tablename__ = "calendar_events"
    __table_args__ = (
        Index("ix_calendar_event_group_start", "group_id", "start_at"),
        Index("ix_calendar_event_group_end", "group_id", "end_at"),
        Index("ix_calendar_event_group_active", "group_id", "deleted_at"),
        CheckConstraint("char_length(title) >= 1", name="ck_calendar_event_title_nonempty"),
        CheckConstraint("end_at >= start_at", name="ck_calendar_event_valid_range"),
        CheckConstraint("recurrence_interval >= 1", name="ck_calendar_event_recur_interval"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    calendar_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("home_calendars.id", ondelete="CASCADE"), index=True
    )
    label_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("calendar_event_labels.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(180))
    description: Mapped[str | None] = mapped_column(String(2000))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    is_all_day: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    timezone: Mapped[str] = mapped_column(String(100), default="Europe/London")
    location_text: Mapped[str | None] = mapped_column(String(200))
    # Location Services (docs/architecture/location-services.md §8): the
    # selected place behind location_text, validated by
    # mykhaya.location.snapshot.LocationSnapshot. NULL for manual or legacy
    # locations. Never a raw provider payload.
    # none_as_null: Python None must be SQL NULL, never a JSON 'null' value
    # (the database CHECK constraint accepts only NULL or an object).
    location_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    reminder_minutes: Mapped[int | None] = mapped_column(Integer)
    recurrence: Mapped[RecurrencePattern] = mapped_column(
        Enum(RecurrencePattern, name="recurrence_pattern"),
        default=RecurrencePattern.none,
        server_default=RecurrencePattern.none.value,
    )
    recurrence_interval: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    recurrence_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # User-facing inclusive calendar date for the final recurrence occurrence.
    # NULL preserves the existing indefinite recurrence behaviour.
    recurrence_end_date: Mapped[date | None] = mapped_column(Date)
    recurrence_count: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    last_edited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class CalendarEventMember(UuidTimeMixin, Base):
    __tablename__ = "calendar_event_members"
    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_event_member"),
        Index("ix_event_member_group_user", "group_id", "user_id"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # Existing rows are accepted by the migration default. Declining is a
    # participant state, not a visibility state, and is therefore kept on the
    # event membership row.
    attendance_status: Mapped[str] = mapped_column(
        String(10), default="accepted", server_default="accepted"
    )


class CalendarEventActivity(UuidTimeMixin, Base):
    __tablename__ = "calendar_event_activity"
    __table_args__ = (Index("ix_event_activity_event_created", "event_id", "created_at"),)
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="CASCADE"), index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(String(300))


class CalendarEventException(UuidTimeMixin, Base):
    """A single occurrence-level divergence from a recurring CalendarEvent's
    generated series — either "this occurrence is deleted" or "this
    occurrence's effective values differ from the base event". Read by
    mykhaya.calendar_occurrences.expand_occurrences, which is the only
    place that turns a (base event, exception) pair into the effective
    occurrence a client actually sees — see that module's docstring.

    `occurrence_start` is the CANONICAL original generated occurrence
    start (the exact instant expand_occurrences would have produced for
    this event with no exception applied) — never the edited/moved value.
    This is what keeps identity stable across a move: moving 15 Sep 18:00
    to 16 Sep 19:00 still looks up/creates the exception row keyed by
    "15 Sep 18:00", so reopening the moved event edits the same row rather
    than creating a second one, and the original slot is never
    regenerated. The effective (possibly moved) time lives in the
    nullable `start_at`/`end_at` override columns below.
    """

    __tablename__ = "calendar_event_exceptions"
    __table_args__ = (
        # The core invariant this whole feature depends on: at most one
        # exception per (event, canonical occurrence) — never two
        # competing overrides/deletes for the same generated instance,
        # including under concurrent double-submit/retry (see
        # routers.calendar's upsert path, which relies on this constraint
        # via ON CONFLICT / a race-safe read-then-write).
        UniqueConstraint("event_id", "occurrence_start", name="uq_event_exception_occurrence"),
        Index("ix_event_exception_event", "event_id"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("calendar_events.id", ondelete="CASCADE"), index=True
    )
    occurrence_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Override fields. NULL means "use the base CalendarEvent's own
    # current value" for every column below except start_at/end_at, which
    # are always populated together on a non-deleted exception (an
    # override always has a concrete effective time, even one identical
    # to the canonical occurrence — e.g. a title-only edit still stores
    # start_at/end_at so a later base-event time change can't silently
    # drag an already-overridden occurrence along with it).
    title: Mapped[str | None] = mapped_column(String(180))
    description: Mapped[str | None] = mapped_column(String(2000))
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_all_day: Mapped[bool | None] = mapped_column(Boolean)
    location_text: Mapped[str | None] = mapped_column(String(200))
    # Location Services: how this occurrence's location relates to the
    # series (mykhaya.location.snapshot.effective_location). `inherit` uses
    # the series label and snapshot, `replace` uses this row's own,
    # `clear` shows no location. Legacy rows written before this column
    # existed (or by an older API during deployment) carry the server
    # default `inherit` with a non-NULL label; that combination is read as
    # `replace`, exactly what NULL-means-inherit meant before.
    location_mode: Mapped[LocationMode] = mapped_column(
        Enum(
            LocationMode,
            name="location_mode",
            # Persist the values ('inherit', 'replace', 'clear'), not the
            # member names (`replacement` differs from its value).
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=LocationMode.inherit,
        server_default=LocationMode.inherit.value,
    )
    # none_as_null: Python None must be SQL NULL, never a JSON 'null' value
    # (the database CHECK constraint accepts only NULL or an object).
    location_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    calendar_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("home_calendars.id", ondelete="SET NULL")
    )
    label_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("calendar_event_labels.id", ondelete="SET NULL")
    )
    reminder_minutes: Mapped[int | None] = mapped_column(Integer)
    # NULL = inherit the base event's current participants; a JSON array
    # (including an empty one) = this occurrence's own explicit member
    # list. Same "list[str] of UUIDs in a JSON column" shape as
    # Invitation.shared_resources below — no new join table for what is,
    # per occurrence, a small, infrequently-diverging list.
    member_ids: Mapped[list[str] | None] = mapped_column(JSON)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    last_edited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class Invitation(UuidTimeMixin, Base):
    __tablename__ = "group_invitations"
    __table_args__ = (Index("ix_invitation_group_email", "group_id", "email"),)
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[Role] = mapped_column(Enum(Role, name="membership_role", create_type=False))
    relationship: Mapped[HouseholdRelationship] = mapped_column(
        Enum(HouseholdRelationship, name="household_relationship", create_type=False)
    )
    permission_profile: Mapped[PermissionProfile] = mapped_column(
        Enum(PermissionProfile, name="permission_profile", create_type=False)
    )
    shared_resources: Mapped[list[str]] = mapped_column(JSON, default=list)
    family_sponsorship: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HomeJoinRequestStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    declined = "declined"
    cancelled = "cancelled"


class HomeJoinRequest(UuidTimeMixin, Base):
    """A request to join a Home via its join code (see Group.join_code_hash),
    deliberately its own small model rather than forced into Invitation:
    Invitation already means "an inviter picked a role and sent a token to a
    specific email, accept is immediate" — this is the reverse shape (an
    unknown-to-the-Admin user shows up holding a code, the Admin must review
    and pick a relationship before anything is created), closer to
    CalendarShare's pending_recipient/approve/decline dance than to
    Invitation's accept(). No membership exists until an Admin approves —
    see routers.home_join / routers.groups' join-request endpoints."""

    __tablename__ = "home_join_requests"
    __table_args__ = (
        Index("ix_home_join_request_group_status", "group_id", "status"),
        # Exactly one *pending* request per (Home, user) — re-requesting after
        # a decline/cancel is allowed (a fresh row), just never two pending
        # rows for the same pair at once.
        Index(
            "uq_home_join_request_pending_group_user",
            "group_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    method: Mapped[str] = mapped_column(String(20), default="join_code", server_default="join_code")
    status: Mapped[HomeJoinRequestStatus] = mapped_column(
        Enum(HomeJoinRequestStatus, name="home_join_request_status"),
        default=HomeJoinRequestStatus.pending,
        server_default=HomeJoinRequestStatus.pending.value,
    )
    # Chosen by the approving Home Admin at approval time, not by the
    # requester — see routers' approve endpoint. NULL until decided.
    relationship: Mapped[HouseholdRelationship | None] = mapped_column(
        Enum(HouseholdRelationship, name="household_relationship", create_type=False)
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CalendarShare(UuidTimeMixin, Base):
    """One recipient's access to one calendar, outside the calendar's own Home —
    the external-sharing analogue of WishlistShare (see routers.wishlists), not
    of Membership: accepting a CalendarShare never creates a Membership row and
    never grants any capability beyond this one calendar. `resource_type` exists
    so a future Wishlist/List external-share can reuse this table rather than
    inventing a parallel one (see docs — "Connections foundation"), even though
    "calendar" is the only value used today.

    Unlike WishlistShare (access granted the instant the sharer confirms a
    recipient), this carries the fuller Invitation-style token/expiry/accept
    lifecycle plus an approval step, because product requirements call for an
    explicit recipient accept/decline and, for non-admin-initiated requests, a
    Home Admin approval gate — see docs/product and household_permissions
    .Capability.sharing_external.

    The public/email token is derived from this row's id (security.derived_token,
    purpose "calendar_share") exactly like Invitation.token_hash and
    WishlistShare's link token — decoding it yields only this row's id.

    No unique constraint on (calendar_id, recipient_email): declined/revoked
    history rows are kept for audit, so "no other active share exists for this
    pair" is enforced in code under a per-(calendar, recipient) advisory lock
    (mykhaya.routers.calendar_sharing), the same pattern routers.invitations
    uses for home.max_members.
    """

    __tablename__ = "calendar_shares"
    __table_args__ = (
        Index("ix_calendar_share_calendar_status", "calendar_id", "status"),
        Index("ix_calendar_share_recipient_email", "recipient_email"),
        Index("ix_calendar_share_recipient_user", "recipient_user_id"),
    )
    resource_type: Mapped[str] = mapped_column(
        String(20), default="calendar", server_default="calendar"
    )
    calendar_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("home_calendars.id", ondelete="CASCADE"), index=True
    )
    # Denormalised: lets "shared by this Home"/notification copy show the
    # source Home's name without a join through calendar_id, and survives
    # even if the calendar itself is later deleted (FK is SET NULL, not
    # CASCADE, unlike calendar_id above — deleting a shared calendar revokes
    # access via calendar_id but this row, and its audit trail, persist).
    source_group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    recipient_email: Mapped[str] = mapped_column(String(320))
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    permission: Mapped[CalendarSharePermission] = mapped_column(
        Enum(CalendarSharePermission, name="calendar_share_permission")
    )
    status: Mapped[CalendarShareStatus] = mapped_column(
        Enum(CalendarShareStatus, name="calendar_share_status"),
        default=CalendarShareStatus.pending_recipient,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Recipient-owned, editable only by the recipient after acceptance — see
    # spec's "muting a shared calendar must not revoke access."
    notification_preference: Mapped[str] = mapped_column(
        String(20), default="all", server_default="all"
    )
    include_in_briefing: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # NULL (the common case) = the entire calendar is shared. A JSON list of
    # CalendarEventLabel id strings = only events carrying one of those
    # categories are exposed through this share — a display/access *filter*
    # layered on top of the same Home calendar, never a second calendar
    # record (see docs on "category-scoped Home calendar sharing"). Only
    # ever set when the shared calendar is the Home's own (owner_user_id
    # IS NULL) — a Personal Calendar has no categories to filter by, see
    # routers.calendar_sharing.create_share's validation. Checked by
    # notifications.visibility._event_matches_share, the single place this
    # filter is enforced (list, view, and notify all reuse it).
    category_ids: Mapped[list[str] | None] = mapped_column(JSON)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_group_created", "group_id", "created_at"),
        # A user's own recent events (PCC Authentication tab); built
        # concurrently by migration 0127.
        Index(
            "ix_audit_actor_created",
            "actor_user_id",
            "created_at",
            postgresql_where=text("actor_user_id IS NOT NULL"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    group_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str | None] = mapped_column(String(80))
    target_id: Mapped[uuid.UUID | None]
    request_id: Mapped[str | None] = mapped_column(String(80))
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)


class ProductUsageEvent(Base):
    """Privacy-minimised product usage signal; never store user content here."""

    __tablename__ = "product_usage_events"
    __table_args__ = (
        Index("ix_product_usage_events_occurred", "occurred_at"),
        Index("ix_product_usage_events_user_occurred", "user_id", "occurred_at"),
        Index("ix_product_usage_events_group_occurred", "group_id", "occurred_at"),
        Index("ix_product_usage_events_event_occurred", "event_name", "occurred_at"),
        UniqueConstraint("event_key", name="uq_product_usage_events_event_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    event_name: Mapped[ProductUsageEventName] = mapped_column(
        Enum(ProductUsageEventName, name="product_usage_event_name"), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"), index=True
    )
    platform: Mapped[ProductUsagePlatform] = mapped_column(
        Enum(ProductUsagePlatform, name="product_usage_platform"), nullable=False
    )
    module: Mapped[ProductUsageModule | None] = mapped_column(
        Enum(ProductUsageModule, name="product_usage_module"), nullable=True
    )
    app_version: Mapped[str | None] = mapped_column(String(80))
    usage_session_id: Mapped[str | None] = mapped_column(String(64))
    event_key: Mapped[str | None] = mapped_column(String(120))


class ProductUsageDailyAggregate(Base):
    __tablename__ = "product_usage_daily_aggregates"
    __table_args__ = (
        UniqueConstraint(
            "reporting_date",
            "metric",
            "module",
            "platform",
            name="uq_product_usage_daily_dimension",
        ),
        Index("ix_product_usage_daily_reporting_date", "reporting_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    reporting_date: Mapped[date] = mapped_column(Date, nullable=False)
    metric: Mapped[str] = mapped_column(String(40), nullable=False)
    module: Mapped[ProductUsageModule | None] = mapped_column(
        Enum(ProductUsageModule, name="product_usage_module", create_type=False)
    )
    platform: Mapped[ProductUsagePlatform | None] = mapped_column(
        Enum(ProductUsagePlatform, name="product_usage_platform", create_type=False)
    )
    value: Mapped[int] = mapped_column(Integer, nullable=False)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_pending", "processed_at", "available_at"),
        UniqueConstraint("dedupe_key", name="uq_outbox_events_dedupe_key"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    topic: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    # Durable identity for a scheduled occurrence. Nullable because ordinary
    # transactional notifications do not have a recurring schedule identity.
    dedupe_key: Mapped[str | None] = mapped_column(String(255))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(500))


class WorkerJobRecord(Base):
    __tablename__ = "worker_job_records"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    outbox_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("outbox_events.id", ondelete="SET NULL"), unique=True
    )
    topic: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(500))


class PlatformAdministrator(UuidTimeMixin, Base):
    __tablename__ = "platform_administrators"
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[PlatformRole] = mapped_column(
        Enum(
            PlatformRole,
            name="platform_role",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # True once at least one second factor (TOTP or a WebAuthn credential) is
    # enrolled. Never set directly by an endpoint that isn't the enrollment
    # completion itself — see mykhaya.platform_mfa.
    mfa_enrolled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Encrypted with the same mykhaya.secrets_crypto approach as the SMTP/VAPID
    # secrets — never plaintext at rest, never returned by any endpoint once set.
    totp_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    totp_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlatformAdministratorInvitation(UuidTimeMixin, Base):
    """The only normal path to a new PlatformAdministrator row besides the
    one-time bootstrap script — see mykhaya.routers.platform's
    /administrators/invitations endpoints. The token itself is never stored:
    only its HMAC (token_hash, same convention as Session/ActionToken), and it
    is genuinely random (secrets.token_urlsafe) rather than derived from this
    row's id, specifically so reissuing can invalidate the previous token by
    simply overwriting token_hash — the old raw value stops matching anything."""

    __tablename__ = "platform_administrator_invitations"
    email: Mapped[str] = mapped_column(String(320), index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[PlatformRole] = mapped_column(
        Enum(
            PlatformRole,
            name="platform_role",
            values_callable=lambda enum: [item.value for item in enum],
            create_type=False,
        )
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlatformSession(UuidTimeMixin, Base):
    __tablename__ = "platform_sessions"
    administrator_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    idle_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    absolute_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    authenticated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(String(300), default="Unknown device")
    source_ip: Mapped[str] = mapped_column(String(64))
    status: Mapped[PlatformSessionStatus] = mapped_column(
        Enum(PlatformSessionStatus, name="platform_session_status"),
        default=PlatformSessionStatus.full,
        server_default=PlatformSessionStatus.full.value,
    )


class AdminWebAuthnCredential(UuidTimeMixin, Base):
    """A registered passkey/security key for a platform administrator. Standard
    WebAuthn public-key credential storage — see mykhaya.platform_mfa. Never
    stores a private key; the private key never leaves the authenticator."""

    __tablename__ = "admin_webauthn_credentials"
    administrator_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="CASCADE"), index=True
    )
    # Base64url-encoded credential ID, as returned by the authenticator — the
    # handle used to look up this credential on every authentication attempt.
    credential_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    public_key: Mapped[str] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Chosen by the administrator at registration time (e.g. "YubiKey 5C",
    # "iPhone Face ID") — display only, never used for lookup.
    label: Mapped[str] = mapped_column(String(100))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserPasskey(UuidTimeMixin, Base):
    """Public WebAuthn credential material for an adult MyKhaya user.

    This is intentionally a separate security realm/table from PCC administrator
    credentials. Private keys and biometric data remain on the authenticator.
    """

    __tablename__ = "user_passkeys"
    __table_args__ = (Index("ix_user_passkeys_user_active", "user_id", "revoked_at"),)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    credential_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    public_key: Mapped[str] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    label: Mapped[str] = mapped_column(String(100), default="Passkey 1")
    # The browser-reported `authenticatorAttachment` from the registration
    # ceremony ("platform" | "cross-platform"), or null for a credential
    # registered before this was recorded, or if the browser didn't report
    # it. Informational only — never used for a security decision (the
    # WebAuthn assertion is what's actually verified either way) — purely so
    # the Biometric sign-in UI can tell "this device's own Face ID/Touch
    # ID/Windows Hello" apart from a roaming/password-manager-stored
    # credential registered under the old generic "passkey" UX, and offer
    # re-enrolment rather than silently misrepresenting it as biometric.
    authenticator_attachment: Mapped[str | None] = mapped_column(String(20))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdminRecoveryCode(UuidTimeMixin, Base):
    __tablename__ = "admin_recovery_codes"
    administrator_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="CASCADE"), index=True
    )
    # HMAC-SHA256 (mykhaya.security.hash_secret), same convention as session/
    # action tokens — a recovery code is a high-entropy single-use secret, not a
    # low-entropy PIN, so it doesn't need pwdlib's slower password hashing.
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BackupRun(UuidTimeMixin, Base):
    """One row per backup attempt, written by infrastructure/scripts/backup.sh on
    completion — see docs/operations/backup-and-restore.md. The application never
    triggers a backup itself; this table only records outcomes so the Control
    Centre can show authoritative last-success/overdue state instead of assuming
    health from the presence of a backup directory."""

    __tablename__ = "backup_runs"
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    succeeded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    # Free-text but never a raw stack trace or secret — the script only ever
    # writes short, fixed operational messages here.
    detail: Mapped[str | None] = mapped_column(String(500))


class AdministrativeAuditEvent(Base):
    __tablename__ = "administrative_audit_events"
    __table_args__ = (
        Index("ix_admin_audit_created", "created_at"),
        Index("ix_admin_audit_target", "target_type", "target_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    administrator_role: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str | None] = mapped_column(String(80))
    target_id: Mapped[uuid.UUID | None]
    outcome: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str | None] = mapped_column(String(500))
    source_ip: Mapped[str] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(80))
    session_reference: Mapped[str | None] = mapped_column(String(64))
    previous_values: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    new_values: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    failure_category: Mapped[str | None] = mapped_column(String(80))


class AdministrativeNote(UuidTimeMixin, Base):
    __tablename__ = "administrative_notes"
    __table_args__ = (Index("ix_admin_note_target", "target_type", "target_id"),)
    administrator_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="RESTRICT")
    )
    target_type: Mapped[str] = mapped_column(String(30))
    target_id: Mapped[uuid.UUID]
    body: Mapped[str] = mapped_column(String(1000))


class SecurityEvent(Base):
    __tablename__ = "security_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    severity: Mapped[str] = mapped_column(String(20), index=True)
    outcome: Mapped[str] = mapped_column(String(30))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    source_ip: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(80))
    safe_detail: Mapped[str | None] = mapped_column(String(500))


class SmtpConnectionSecurity(StrEnum):
    none = "none"
    starttls = "starttls"
    tls = "tls"


class PlatformSmtpSettings(UuidTimeMixin, Base):
    """Platform-Admin-managed SMTP configuration. Single row; app logic enforces that.

    Authoritative for application email whenever enabled; local environment SMTP is
    only a development/test fallback — see mykhaya.mailer.resolve_smtp_config and
    docs/architecture/platform-control-centre.md.
    """

    __tablename__ = "platform_smtp_settings"
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    host: Mapped[str] = mapped_column(String(255), default="", server_default="")
    port: Mapped[int] = mapped_column(Integer, default=587, server_default="587")
    connection_security: Mapped[SmtpConnectionSecurity] = mapped_column(
        Enum(
            SmtpConnectionSecurity,
            name="smtp_connection_security",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=SmtpConnectionSecurity.starttls,
        server_default=SmtpConnectionSecurity.starttls.value,
    )
    auth_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    username: Mapped[str | None] = mapped_column(String(320))
    encrypted_password: Mapped[str | None] = mapped_column(Text)
    sender_name: Mapped[str] = mapped_column(
        String(100), default="MyKhaya", server_default="MyKhaya"
    )
    sender_email: Mapped[str] = mapped_column(String(320), default="", server_default="")
    reply_to: Mapped[str | None] = mapped_column(String(320))
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class PlatformSetting(UuidTimeMixin, Base):
    __tablename__ = "platform_settings"
    key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


# Personal app themes — environment-local platform configuration. Theme
# implementations live in code (mykhaya.themes.THEMES); these rows only say
# whether a registered seasonal theme is switched on and when it is offered.
# Classic is built in and never stored. See docs/architecture/app-themes.md.
APP_THEME_KEYS_SQL = "('christmas')"


APP_THEME_ACTIVATION_MODES_SQL = "('manual', 'invite', 'automatic')"


class PlatformTheme(UuidTimeMixin, Base):
    __tablename__ = "platform_themes"
    __table_args__ = (
        CheckConstraint(f"theme_key IN {APP_THEME_KEYS_SQL}", name="ck_platform_themes_key"),
        CheckConstraint(
            f"activation_mode IN {APP_THEME_ACTIVATION_MODES_SQL}",
            name="ck_platform_themes_activation_mode",
        ),
        # Invitation and automatic activation are authorised for one seasonal
        # occurrence only; Manual has none (ADR 0015 amendment, 2026-12-07).
        CheckConstraint(
            "(activation_mode = 'manual') = (activation_season_starts_on IS NULL)",
            name="ck_platform_themes_activation_season",
        ),
        # The welcome announcement revision belongs to one seasonal occurrence;
        # revision 0 (the original welcome) has none.
        CheckConstraint(
            "welcome_revision >= 0 AND "
            "(welcome_revision = 0) = (welcome_revision_season_starts_on IS NULL)",
            name="ck_platform_themes_welcome_revision",
        ),
    )
    theme_key: Mapped[str] = mapped_column(String(40), unique=True)
    # Per-theme kill switch, seeded off. Classic has no row and cannot be
    # switched off.
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # When set, selections made at or before this instant stop applying, so a
    # theme switched off and on again never silently reactivates for people
    # who chose it earlier.
    selections_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    # How eligible people get the theme: 'manual' (the default: each person
    # chooses it), 'invite' (a one-off welcome invites them) or 'automatic'
    # (applied without a stored choice, until they return to Classic).
    activation_mode: Mapped[str] = mapped_column(
        String(20), default="manual", server_default="manual"
    )
    # The first day of the seasonal occurrence (the theme's permitted range)
    # that 'invite'/'automatic' was authorised for. Any other occurrence is
    # Manual, so an authorisation lapses by itself when its season ends,
    # with no scheduled job, and never recurs without a new PCC decision.
    activation_season_starts_on: Mapped[date | None] = mapped_column(Date)
    # Whether automatic activation also shows the welcome sheet. Invitation
    # always does: the welcome is the invitation.
    welcome_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # The welcome announcement revision for one seasonal occurrence (ADR 0015
    # amendment, 2026-12-08). 0 is the original welcome; PCC's "Reissue"
    # increments it, so everyone eligible is offered it again when they are
    # next evaluated. A revision stored for another occurrence counts as 0,
    # so each season starts with the original welcome.
    welcome_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    welcome_revision_season_starts_on: Mapped[date | None] = mapped_column(Date)
    welcome_reissued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    welcome_reissued_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "platform_administrators.id",
            ondelete="SET NULL",
            name="fk_platform_themes_welcome_reissued_by",
        )
    )


class PlatformThemeWindow(UuidTimeMixin, Base):
    __tablename__ = "platform_theme_windows"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('annual', 'single_day', 'one_off', 'permanent')",
            name="ck_platform_theme_windows_kind",
        ),
        CheckConstraint(
            "(kind = 'annual' AND start_month IS NOT NULL AND start_day IS NOT NULL "
            "AND end_month IS NOT NULL AND end_day IS NOT NULL "
            "AND start_date IS NULL AND end_date IS NULL) "
            "OR (kind = 'single_day' AND start_date IS NOT NULL AND end_date IS NULL "
            "AND start_month IS NULL AND start_day IS NULL "
            "AND end_month IS NULL AND end_day IS NULL) "
            "OR (kind = 'one_off' AND start_date IS NOT NULL AND end_date IS NOT NULL "
            "AND end_date > start_date AND start_month IS NULL AND start_day IS NULL "
            "AND end_month IS NULL AND end_day IS NULL) "
            "OR (kind = 'permanent' AND start_date IS NULL AND end_date IS NULL "
            "AND start_month IS NULL AND start_day IS NULL "
            "AND end_month IS NULL AND end_day IS NULL)",
            name="ck_platform_theme_windows_shape",
        ),
        CheckConstraint(
            "(start_month IS NULL OR start_month BETWEEN 1 AND 12) "
            "AND (end_month IS NULL OR end_month BETWEEN 1 AND 12) "
            "AND (start_day IS NULL OR start_day BETWEEN 1 AND 31) "
            "AND (end_day IS NULL OR end_day BETWEEN 1 AND 31) "
            "AND NOT (start_month = 2 AND start_day = 29) "
            "AND NOT (end_month = 2 AND end_day = 29)",
            name="ck_platform_theme_windows_month_day",
        ),
    )
    theme_key: Mapped[str] = mapped_column(
        ForeignKey("platform_themes.theme_key", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))
    start_month: Mapped[int | None] = mapped_column(Integer)
    start_day: Mapped[int | None] = mapped_column(Integer)
    end_month: Mapped[int | None] = mapped_column(Integer)
    end_day: Mapped[int | None] = mapped_column(Integer)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class SignupMode(StrEnum):
    normal = "normal"
    beta_only = "beta_only"
    mixed = "mixed"
    closed = "closed"


class BetaProgrammeStatus(StrEnum):
    active = "active"
    archived = "archived"


class BetaWaitlistStatus(StrEnum):
    waiting = "waiting"
    invited = "invited"
    joined = "joined"
    expired = "expired"
    declined = "declined"
    removed = "removed"


class BetaInvitationStatus(StrEnum):
    reserved = "reserved"
    redeemed = "redeemed"
    expired = "expired"
    cancelled = "cancelled"


class BetaEnrollmentStatus(StrEnum):
    active = "active"
    withdrawn = "withdrawn"
    released = "released"


class BetaPendingRegistration(UuidTimeMixin, Base):
    __tablename__ = "beta_pending_registrations"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_beta_pending_registration_token"),
        Index("ix_beta_pending_registration_user_expires", "user_id", "expires_at"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    programme_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("beta_programmes.id", ondelete="CASCADE"), index=True
    )
    # The durable "this account was created through the Founding Beta" intent,
    # consumed when the verified user enrols. Home name and Beta Terms are
    # collected after verification (null on rows created since 0114).
    home_name: Mapped[str | None] = mapped_column(String(100))
    terms_version: Mapped[str | None] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64))
    invitation_token_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BetaProgramme(UuidTimeMixin, Base):
    __tablename__ = "beta_programmes"
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    max_homes: Mapped[int] = mapped_column(Integer)
    waitlist_enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    show_remaining_publicly: Mapped[bool] = mapped_column(Boolean, server_default="false")
    terms_version: Mapped[str] = mapped_column(String(80))
    invitation_ttl_days: Mapped[int] = mapped_column(Integer, server_default="7")
    # Site-wide app links (homepage and Founding Beta page), managed with the
    # rest of the programme settings in PCC. Empty = not shown.
    ios_app_url: Mapped[str | None] = mapped_column(String(500))
    android_app_url: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[BetaProgrammeStatus] = mapped_column(
        Enum(BetaProgrammeStatus, name="beta_programme_status"),
        default=BetaProgrammeStatus.active,
        server_default=BetaProgrammeStatus.active.value,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class BetaWaitlistEntry(UuidTimeMixin, Base):
    __tablename__ = "beta_waitlist_entries"
    __table_args__ = (
        UniqueConstraint(
            "programme_id", "normalized_email", name="uq_beta_waitlist_programme_email"
        ),
        Index("ix_beta_waitlist_programme_status", "programme_id", "status"),
    )
    programme_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("beta_programmes.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(320))
    normalized_email: Mapped[str] = mapped_column(String(320))
    country: Mapped[str] = mapped_column(String(2))
    household_size: Mapped[int | None] = mapped_column(Integer)
    use_case: Mapped[str | None] = mapped_column(String(500))
    marketing_consent: Mapped[bool] = mapped_column(Boolean, server_default="false")
    status: Mapped[BetaWaitlistStatus] = mapped_column(
        Enum(BetaWaitlistStatus, name="beta_waitlist_status"),
        default=BetaWaitlistStatus.waiting,
        server_default=BetaWaitlistStatus.waiting.value,
        index=True,
    )


class BetaInvitation(UuidTimeMixin, Base):
    __tablename__ = "beta_invitations"
    __table_args__ = (Index("ix_beta_invitation_programme_status", "programme_id", "status"),)
    programme_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("beta_programmes.id", ondelete="CASCADE"), index=True
    )
    waitlist_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("beta_waitlist_entries.id", ondelete="SET NULL"), index=True
    )
    email: Mapped[str] = mapped_column(String(320))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[BetaInvitationStatus] = mapped_column(
        Enum(BetaInvitationStatus, name="beta_invitation_status"),
        default=BetaInvitationStatus.reserved,
        server_default=BetaInvitationStatus.reserved.value,
    )
    accepted_home_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL")
    )
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class BetaEnrollment(UuidTimeMixin, Base):
    __tablename__ = "beta_enrollments"
    __table_args__ = (
        UniqueConstraint("programme_id", "home_id", name="uq_beta_enrollment_programme_home"),
        UniqueConstraint(
            "programme_id", "joined_user_id", name="uq_beta_enrollment_programme_user"
        ),
        Index(
            "uq_beta_enrollment_programme_email_retained",
            "programme_id",
            "normalized_email",
            unique=True,
            postgresql_where=text("normalized_email IS NOT NULL"),
        ),
        Index("ix_beta_enrollment_programme_counted", "programme_id", "capacity_exempt"),
    )
    programme_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("beta_programmes.id", ondelete="RESTRICT"), index=True
    )
    home_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="RESTRICT"), index=True
    )
    joined_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    normalized_email: Mapped[str | None] = mapped_column(String(320), index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    joined_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    terms_version: Mapped[str] = mapped_column(String(80))
    source_invitation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("beta_invitations.id", ondelete="SET NULL")
    )
    capacity_exempt: Mapped[bool] = mapped_column(Boolean, server_default="false")
    status: Mapped[BetaEnrollmentStatus] = mapped_column(
        Enum(BetaEnrollmentStatus, name="beta_enrollment_status"),
        default=BetaEnrollmentStatus.active,
        server_default=BetaEnrollmentStatus.active.value,
        index=True,
    )
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    status_reason: Mapped[str | None] = mapped_column(String(500))


class FeatureFlag(UuidTimeMixin, Base):
    __tablename__ = "feature_flags"
    key: Mapped[FeatureKey] = mapped_column(Enum(FeatureKey, name="feature_key"), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    release_state: Mapped[str | None] = mapped_column(String(30))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class FeatureOverride(UuidTimeMixin, Base):
    __tablename__ = "feature_overrides"
    __table_args__ = (UniqueConstraint("feature_key", "group_id", name="uq_feature_group"),)
    feature_key: Mapped[FeatureKey] = mapped_column(
        Enum(FeatureKey, name="feature_key", create_type=False)
    )
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    enabled: Mapped[bool] = mapped_column(Boolean)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class BudgetActualSource(StrEnum):
    manual = "manual"
    entries = "entries"


class BudgetItemType(StrEnum):
    fixed = "fixed"
    variable = "variable"


class BudgetSharingLevel(StrEnum):
    summary = "summary"
    categories = "categories"
    full = "full"


class BudgetProfile(UuidTimeMixin, Base):
    """A personal Budget owned by one adult User, never by a Home."""

    __tablename__ = "budget_profiles"
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    currency: Mapped[str] = mapped_column(String(3), default="GBP", server_default="GBP")
    month_start_day: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    default_view: Mapped[str] = mapped_column(
        String(20), default="personal", server_default="personal"
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetMonth(UuidTimeMixin, Base):
    __tablename__ = "budget_months"
    __table_args__ = (UniqueConstraint("profile_id", "year", "month", name="uq_budget_month"),)
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_profiles.id", ondelete="CASCADE"), index=True
    )
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetCategory(UuidTimeMixin, Base):
    __tablename__ = "budget_categories"
    __table_args__ = (
        UniqueConstraint("profile_id", "name", name="uq_budget_category_name"),
        Index("ix_budget_category_profile_active", "profile_id", "archived_at"),
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_profiles.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetItem(UuidTimeMixin, Base):
    """Reusable planned item inside a personal Budget category."""

    __tablename__ = "budget_items"
    __table_args__ = (
        Index("ix_budget_item_profile_active", "profile_id", "archived_at"),
        Index("ix_budget_item_category_active", "category_id", "archived_at"),
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_profiles.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_categories.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    item_type: Mapped[BudgetItemType] = mapped_column(
        Enum(
            BudgetItemType,
            name="budget_item_type",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        nullable=False,
    )
    default_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    recurring: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(String(1000))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetIncomeSource(UuidTimeMixin, Base):
    __tablename__ = "budget_income_sources"
    __table_args__ = (
        UniqueConstraint("profile_id", "name", name="uq_budget_income_source_name"),
        Index("ix_budget_income_source_profile_active", "profile_id", "archived_at"),
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_profiles.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    usual_payday_day: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    recurring: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetMonthCategory(UuidTimeMixin, Base):
    __tablename__ = "budget_month_categories"
    __table_args__ = (UniqueConstraint("month_id", "category_id", name="uq_budget_month_category"),)
    month_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_months.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_categories.id", ondelete="RESTRICT"), index=True
    )
    category_name: Mapped[str] = mapped_column(String(100))
    planned_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    actual_source: Mapped[BudgetActualSource] = mapped_column(
        Enum(
            BudgetActualSource,
            name="budget_actual_source",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=BudgetActualSource.manual,
        server_default=BudgetActualSource.manual.value,
    )
    manual_actual: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    fixed_actual: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), default=Decimal("0"), server_default="0"
    )
    note: Mapped[str | None] = mapped_column(String(1000))


class BudgetMonthItem(UuidTimeMixin, Base):
    """Historical planned-item snapshot; never used for actual calculations."""

    __tablename__ = "budget_month_items"
    __table_args__ = (
        UniqueConstraint("month_id", "budget_item_id", name="uq_budget_month_item"),
        Index("ix_budget_month_item_month_id", "month_id"),
        Index("ix_budget_month_item_budget_item_id", "budget_item_id"),
    )
    month_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_months.id", ondelete="CASCADE"), index=True
    )
    budget_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_items.id", ondelete="SET NULL"), index=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_categories.id", ondelete="RESTRICT"), index=True
    )
    name_snapshot: Mapped[str] = mapped_column(String(160))
    item_type_snapshot: Mapped[BudgetItemType] = mapped_column(
        Enum(
            BudgetItemType,
            name="budget_item_type",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        nullable=False,
    )
    planned_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    note: Mapped[str | None] = mapped_column(String(1000))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetMonthIncome(UuidTimeMixin, Base):
    __tablename__ = "budget_month_income"
    __table_args__ = (UniqueConstraint("month_id", "source_id", name="uq_budget_month_income"),)
    month_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_months.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_income_sources.id", ondelete="RESTRICT"), index=True
    )
    source_name: Mapped[str] = mapped_column(String(100))
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    received_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, server_default="0")
    usual_payday_day: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    recurring: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    received_date: Mapped[date | None] = mapped_column(Date)


class BudgetSpendingEntry(UuidTimeMixin, Base):
    __tablename__ = "budget_spending_entries"
    month_category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_month_categories.id", ondelete="CASCADE"), index=True
    )
    description: Mapped[str] = mapped_column(String(200))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    spent_on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(1000))
    budget_month_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_month_items.id", ondelete="SET NULL"), index=True
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BudgetPartnerShare(UuidTimeMixin, Base):
    __tablename__ = "budget_partner_shares"
    __table_args__ = (
        UniqueConstraint("profile_id", "partner_user_id", name="uq_budget_partner_share"),
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_profiles.id", ondelete="CASCADE"), index=True
    )
    partner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    level: Mapped[BudgetSharingLevel] = mapped_column(
        Enum(
            BudgetSharingLevel,
            name="budget_sharing_level",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=BudgetSharingLevel.summary,
        server_default=BudgetSharingLevel.summary.value,
    )
    category_ids: Mapped[list[str] | None] = mapped_column(JSON)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChildProfile(UuidTimeMixin, Base):
    __tablename__ = "child_profiles"
    __table_args__ = (
        # Denormalized from Membership.group_id (a membership never moves between
        # Homes, so this is safe to duplicate) specifically so this uniqueness can be
        # a real database constraint rather than a check-then-write application
        # query: Postgres serialises the two concurrent inserts/updates and rejects
        # whichever loses the race with a real IntegrityError, so
        # "Home + username_normalised" can never end up duplicated even under
        # concurrent requests. NULLs (login not configured) are exempt as usual —
        # Postgres unique indexes never treat two NULLs as equal.
        UniqueConstraint(
            "group_id", "username_normalised", name="uq_child_login_username_per_home"
        ),
    )
    membership_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("group_memberships.id", ondelete="CASCADE"), unique=True, index=True
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    age_band: Mapped[ChildAgeBand] = mapped_column(Enum(ChildAgeBand, name="child_age_band"))
    permissions: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict)
    transition_status: Mapped[ChildTransitionStatus] = mapped_column(
        Enum(ChildTransitionStatus, name="child_transition_status"),
        default=ChildTransitionStatus.child,
    )
    birth_month: Mapped[int | None] = mapped_column(Integer)
    birth_day: Mapped[int | None] = mapped_column(Integer)
    birth_year: Mapped[int | None] = mapped_column(Integer)
    birthday_visible: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Managed Child sign-in (optional, parent-configured) — the Child remains this
    # same managed identity, never converted into a normal email/password User.
    # Username uniqueness within the Home is a real database constraint — see
    # uq_child_login_username_per_home above — backed by an application-layer
    # pre-check in children.py for a friendly error message on the common case.
    login_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    username_normalised: Mapped[str | None] = mapped_column(String(32))
    # A pwdlib hash (the same hasher as adult passwords, see mykhaya.security), never
    # the raw PIN. Cleared whenever login is disabled — see children.py's disable path.
    pin_hash: Mapped[str | None] = mapped_column(Text)
    login_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardianAssignment(UuidTimeMixin, Base):
    __tablename__ = "guardian_assignments"
    __table_args__ = (
        UniqueConstraint("child_profile_id", "guardian_membership_id", name="uq_child_guardian"),
    )
    child_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("child_profiles.id", ondelete="CASCADE"), index=True
    )
    guardian_membership_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("group_memberships.id", ondelete="CASCADE"), index=True
    )
    assigned_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )


class LegalAudience(StrEnum):
    """Who a LegalDocument is written for and, therefore, which
    LegalAcceptance record_type(s) it is ever accepted/acknowledged/
    authorised through — see LegalRecordType. adult documents (Terms,
    Privacy Policy, Cookie Policy) are acted on directly by a User via
    user_acceptance/user_acknowledgement. child documents (the Family &
    Children's Privacy Notice) are never "accepted" by anyone as a
    contractual matter; they are authorised by a guardian on the child's
    behalf (guardian_authorisation) and separately acknowledged as read by
    the child's own managed sign-in (child_notice_acknowledgement)."""

    adult = "adult"
    child = "child"


class LegalDocumentScope(StrEnum):
    """The product surface to which a legal document applies."""

    global_ = "global"
    founding_beta = "founding_beta"


class LegalDocumentPurpose(StrEnum):
    """Stable functional slots; document keys remain administrator metadata."""

    terms = "terms"
    privacy = "privacy"
    cookies = "cookies"
    children_privacy = "children_privacy"
    founding_beta_terms = "founding_beta_terms"


class LegalActionVerb(StrEnum):
    """The verb PCC/consumer UI should use for an adult-audience document's
    user_acceptance/user_acknowledgement record — e.g. Terms are "accepted",
    a Privacy Policy is "acknowledged". Only meaningful for
    LegalAudience.adult; child-audience documents use the fixed
    authorise/acknowledge verbs implied by their record_type instead."""

    accept = "accept"
    acknowledge = "acknowledge"


class LegalDocumentVersionStatus(StrEnum):
    draft = "draft"
    scheduled = "scheduled"
    published = "published"
    superseded = "superseded"
    unpublished = "unpublished"


class LegalReacceptanceScope(StrEnum):
    """Who must act on THIS version for it to count as satisfied, decided
    deliberately by the publishing administrator (never inferred) — see
    routers.platform_legal's publish endpoint. Applies uniformly to both
    audiences a document version can have action recorded against (adult
    user_acceptance/user_acknowledgement, or child-document
    guardian_authorisation/child_notice_acknowledgement): a user/guardian/
    child who already has a record against an earlier version of this same
    document is "grandfathered" (still compliant) unless this is
    all_existing_users."""

    # No one is required to act on this version specifically (e.g. a wording/
    # formatting fix) — a prior acceptance of any earlier version of this
    # document, if one exists, continues to satisfy compliance. A brand-new
    # user/guardian/child with no prior record still is not asked to act on
    # a none-scoped version; this scope is for genuinely non-substantive
    # documents/edits only, never for a document's first published version.
    none = "none"
    # Existing users/guardians/children who already hold a record against an
    # earlier version of this document remain compliant (identical effect to
    # `none` for them); only a party with zero prior record for this
    # document must act on this version.
    new_users_only = "new_users_only"
    # Every user/guardian/child must act on this exact version, including
    # those who already accepted/acknowledged/were authorised under an
    # earlier version.
    all_existing_users = "all_existing_users"


class LegalRecordType(StrEnum):
    """Deliberately kept distinct rather than collapsed into one generic
    "accepted" flag — see AGENTS.md/the Legal & Compliance brief's insistence
    that a guardian authorising a child's access must never be displayed or
    audited as though the child personally accepted the Terms."""

    # An adult User accepting a contractual document (Terms) in their own
    # right.
    user_acceptance = "user_acceptance"
    # An adult User acknowledging a non-contractual document (Privacy
    # Policy, Cookie Policy) in their own right.
    user_acknowledgement = "user_acknowledgement"
    # A guardian (an adult User, via their own Membership as the child's
    # GuardianAssignment) authorising MyKhaya to process a specific child's
    # information, recorded against the guardian's own user_id AND the
    # child_profile_id — never against the child's user_id.
    guardian_authorisation = "guardian_authorisation"
    # The child's own managed sign-in (SessionKind.managed_child) confirming
    # they have been shown the current Family & Children's Privacy Notice.
    # This is an acknowledgement of having seen the notice, not consent and
    # not Terms acceptance.
    child_notice_acknowledgement = "child_notice_acknowledgement"


class LegalAcceptanceContext(StrEnum):
    signup = "signup"
    beta_registration = "beta_registration"
    beta_enrolment = "beta_enrolment"
    in_app_reacceptance = "in_app_reacceptance"
    login_reauth = "login_reauth"
    policy_update = "policy_update"
    subscription_purchase = "subscription_purchase"
    settings = "settings"
    guardian_child_login_setup = "guardian_child_login_setup"
    child_login_session = "child_login_session"


class LegalPlatform(StrEnum):
    web = "web"
    ios = "ios"
    android = "android"


class LegalEvidenceStatus(StrEnum):
    pending = "pending"
    generating = "generating"
    ready = "ready"
    sending = "sending"
    sent = "sent"
    failed = "failed"
    retry_pending = "retry_pending"


class LegalDocument(UuidTimeMixin, Base):
    """Source-of-truth registry of legal/policy document *types* (Terms,
    Privacy Policy, Family & Children's Privacy Notice, Cookie Policy, and
    any future type) — see routers.platform_legal. `key` is a plain string,
    not a DB enum, specifically so a new document type can be added by
    inserting a row rather than by migration, per the brief's "support
    adding future document types without requiring significant frontend
    changes"."""

    __tablename__ = "legal_documents"
    __table_args__ = (UniqueConstraint("key", name="uq_legal_documents_key"),)

    key: Mapped[str] = mapped_column(String(50))
    display_name: Mapped[str] = mapped_column(String(200))
    audience: Mapped[LegalAudience] = mapped_column(
        Enum(
            LegalAudience,
            name="legal_audience",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    scope: Mapped[LegalDocumentScope] = mapped_column(
        Enum(
            LegalDocumentScope,
            name="legal_document_scope",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=LegalDocumentScope.global_,
        server_default=LegalDocumentScope.global_.value,
    )
    action_verb: Mapped[LegalActionVerb] = mapped_column(
        Enum(
            LegalActionVerb,
            name="legal_action_verb",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=LegalActionVerb.accept,
        server_default=LegalActionVerb.accept.value,
    )
    # Whether ANY version of this document type is ever gated on
    # acceptance/acknowledgement at all — a document type an administrator
    # never intends to require action for (rare; most legal document types
    # will be True) can still be published and displayed with this False,
    # in which case it never appears as "required"/"pending" for any user.
    acceptance_required: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LegalDocumentAssignment(UuidTimeMixin, Base):
    """The PCC-selected document for one fixed platform legal purpose."""

    __tablename__ = "legal_document_assignments"
    __table_args__ = (UniqueConstraint("purpose", name="uq_legal_assignment_purpose"),)

    purpose: Mapped[LegalDocumentPurpose] = mapped_column(
        Enum(
            LegalDocumentPurpose,
            name="legal_document_purpose",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        unique=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_documents.id", ondelete="RESTRICT"), index=True
    )
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class LegalDocumentVersion(UuidTimeMixin, Base):
    """One version of a LegalDocument's content. `content_markdown` of a
    published or superseded version must never be edited in place — see
    routers.platform_legal's publish/supersede handling, which is the only
    place `status` moves off `draft`/`scheduled`. Editing a published
    version's wording is done by creating a new draft version, never by
    mutating this row, so a LegalAcceptance's document_version_id always
    keeps meaning exactly what it meant when it was recorded."""

    __tablename__ = "legal_document_versions"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "version_sequence", name="uq_legal_document_version_sequence"
        ),
        Index("ix_legal_document_versions_document_status", "document_id", "status"),
        Index(
            "uq_legal_active_published_version",
            "document_id",
            "is_test",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
        Index(
            "uq_legal_scheduled_version",
            "document_id",
            "is_test",
            unique=True,
            postgresql_where=text("status = 'scheduled'"),
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_documents.id", ondelete="CASCADE"), index=True
    )
    # Monotonically increasing per document, assigned at creation — the
    # reliable ordering key. `version` is the human-facing label (e.g.
    # "1.0", "1.1", "2.0") an administrator types in and is never assumed
    # to sort correctly on its own.
    version_sequence: Mapped[int] = mapped_column(Integer)
    version: Mapped[str] = mapped_column(String(20))
    status: Mapped[LegalDocumentVersionStatus] = mapped_column(
        Enum(
            LegalDocumentVersionStatus,
            name="legal_document_version_status",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=LegalDocumentVersionStatus.draft,
        server_default=LegalDocumentVersionStatus.draft.value,
    )
    # Test-channel versions share the immutable version/history model but are
    # never considered by production public pages or compliance evaluation.
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    content_markdown: Mapped[str] = mapped_column(Text)
    change_summary: Mapped[str | None] = mapped_column(String(2000))
    effective_date: Mapped[date | None] = mapped_column(Date)
    reacceptance_scope: Mapped[LegalReacceptanceScope] = mapped_column(
        Enum(
            LegalReacceptanceScope,
            name="legal_reacceptance_scope",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=LegalReacceptanceScope.new_users_only,
        server_default=LegalReacceptanceScope.new_users_only.value,
    )
    created_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    published_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_by_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("legal_document_versions.id", ondelete="SET NULL")
    )


class LegalAcceptance(Base):
    """An immutable historical record that a specific action (adult
    acceptance/acknowledgement, guardian authorisation, or child notice
    acknowledgement) happened against an exact, immutable
    LegalDocumentVersion. Deliberately has no updated_at and no PCC edit/
    delete endpoint — see the brief's "never rewrite history". A genuine
    correction must add a separate, audited corrective row, never mutate
    this one.

    record_type decides which of (user_id only) / (user_id + child_profile_id)
    / (child_profile_id only) is populated — see LegalRecordType and the
    ck_legal_acceptance_actor_shape constraint below. document_version_id is
    RESTRICT, not CASCADE: a LegalDocumentVersion this table references must
    never be deletable while acceptance history depends on it (in practice
    versions are never deleted at all, only superseded)."""

    __tablename__ = "legal_acceptances"
    __table_args__ = (
        Index("ix_legal_acceptances_document_version_id", "document_version_id"),
        Index("ix_legal_acceptances_user_id", "user_id"),
        Index("ix_legal_acceptances_child_profile_id", "child_profile_id"),
        CheckConstraint(
            "("
            "  record_type IN ('user_acceptance', 'user_acknowledgement')"
            "  AND user_id IS NOT NULL AND child_profile_id IS NULL"
            ") OR ("
            "  record_type = 'guardian_authorisation'"
            "  AND user_id IS NOT NULL AND child_profile_id IS NOT NULL"
            ") OR ("
            "  record_type = 'child_notice_acknowledgement'"
            "  AND user_id IS NULL AND child_profile_id IS NOT NULL"
            ")",
            name="ck_legal_acceptance_actor_shape",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    is_test: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    record_type: Mapped[LegalRecordType] = mapped_column(
        Enum(
            LegalRecordType,
            name="legal_record_type",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    document_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_document_versions.id", ondelete="RESTRICT")
    )
    # The acting adult: the User themself for user_acceptance/
    # user_acknowledgement, or the guardian's own User for
    # guardian_authorisation. Null for child_notice_acknowledgement — the
    # child's own managed-sign-in User id is intentionally NOT stored here;
    # see child_profile_id, which identifies the child without conflating
    # their managed User row with an adult "user acceptance".
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    child_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("child_profiles.id", ondelete="SET NULL")
    )
    context: Mapped[LegalAcceptanceContext] = mapped_column(
        Enum(
            LegalAcceptanceContext,
            name="legal_acceptance_context",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    platform: Mapped[LegalPlatform] = mapped_column(
        Enum(
            LegalPlatform,
            name="legal_platform",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    app_version: Mapped[str | None] = mapped_column(String(40))
    # A hashed reference (mykhaya.platform_security.safe_session_reference-
    # style), never the raw session token.
    session_reference: Mapped[str | None] = mapped_column(String(64))
    # Recorded only for the higher-stakes adult-performed actions
    # (user_acceptance/user_acknowledgement/guardian_authorisation) — never
    # for child_notice_acknowledgement, per data-minimisation for the child.
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class LegalAcceptanceEvidence(Base):
    """Immutable snapshot and delivery lifecycle for one legal action.

    This is deliberately separate from LegalAcceptance: the acceptance remains
    the legal history record, while this row tracks a reproducible evidence
    artefact and operational delivery without mutating that history.
    """

    __tablename__ = "legal_acceptance_evidence"
    __table_args__ = (
        UniqueConstraint("acceptance_id", name="uq_legal_acceptance_evidence_acceptance"),
        Index("ix_legal_acceptance_evidence_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    acceptance_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_acceptances.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    registered_email: Mapped[str | None] = mapped_column(String(320))
    account_name: Mapped[str | None] = mapped_column(String(100))
    document_name: Mapped[str] = mapped_column(String(200))
    document_version: Mapped[str] = mapped_column(String(20))
    content_markdown: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(String(64))
    accepted_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_timezone: Mapped[str] = mapped_column(String(100), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    platform: Mapped[LegalPlatform] = mapped_column(
        Enum(LegalPlatform, name="legal_platform", create_type=False), nullable=False
    )
    action_type: Mapped[LegalRecordType] = mapped_column(
        Enum(LegalRecordType, name="legal_record_type", create_type=False), nullable=False
    )
    status: Mapped[LegalEvidenceStatus] = mapped_column(
        Enum(
            LegalEvidenceStatus,
            name="legal_evidence_status",
            values_callable=lambda e: [x.value for x in e],
        ),
        default=LegalEvidenceStatus.pending,
        server_default=LegalEvidenceStatus.pending.value,
        nullable=False,
    )
    pdf_storage_key: Mapped[str | None] = mapped_column(String(255))
    pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_status: Mapped[str] = mapped_column(
        String(30), default="pending", server_default="pending"
    )
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    last_error: Mapped[str | None] = mapped_column(String(500))


class IncidentLifecycleState(StrEnum):
    """Where a status incident sits in its own investigation/communication
    process — distinct from ServiceState, which is the customer-facing
    *impact* an incident (or one of its affected services) has. A single
    incident's lifecycle_state changes over time via its
    StatusIncidentUpdate timeline; each affected service's ServiceState
    impact (StatusIncidentService.impact) can independently change
    alongside it (e.g. Monitoring + Degraded, once a fix is deployed but
    not yet fully confirmed)."""

    investigating = "investigating"
    identified = "identified"
    monitoring = "monitoring"
    resolved = "resolved"


class PublicIncident(UuidTimeMixin, Base):
    """A customer-facing status incident (Platform Control Centre's "Status
    & Incidents"). `service`/`state` are the pre-timeline single-service
    columns this table originally had — kept, now nullable, only so
    pre-existing rows stay readable; new code reads affected services and
    their impact from StatusIncidentService instead, and public/lifecycle
    history from StatusIncidentUpdate. See migration
    0040_status_incident_timeline for the additive change that introduced
    multi-service support and the update timeline."""

    __tablename__ = "public_incidents"
    title: Mapped[str] = mapped_column(String(160))
    # The ORIGINAL public message (the first StatusIncidentUpdate's message
    # duplicates this) — kept as a quick-reference/legacy-compat column,
    # not re-read by new incident-detail code, which sources public text
    # from the update timeline.
    message: Mapped[str] = mapped_column(String(1000))
    service: Mapped[str | None] = mapped_column(String(40))
    state: Mapped[ServiceState | None] = mapped_column(
        Enum(
            ServiceState,
            name="service_state",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    lifecycle_state: Mapped[IncidentLifecycleState] = mapped_column(
        Enum(
            IncidentLifecycleState,
            name="incident_lifecycle_state",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=IncidentLifecycleState.investigating,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Platform-Admin-only context (e.g. the real Stripe error behind a
    # "Billing & Subscriptions — Degraded Performance" public incident) —
    # never returned by the public /status endpoint. See
    # routers.status/.platform for the enforced boundary.
    internal_notes: Mapped[str | None] = mapped_column(String(2000))
    # NULL only for an incident opened by automated monitoring (source
    # "automated"); every administrator-created incident still records its
    # author. See mykhaya.monitoring.incidents.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="RESTRICT")
    )
    # "manual" (PCC) or "automated" (mykhaya.monitoring). Automated incidents
    # are ordinary incidents once open: administrators can update, resolve or
    # delete them through the existing endpoints.
    source: Mapped[str] = mapped_column(String(20), default="manual", server_default="manual")
    # The public service key automated monitoring opened this incident for,
    # used to find "the open automated incident for this service" without
    # parsing titles. NULL for manual incidents.
    monitor_service_key: Mapped[str | None] = mapped_column(String(60), index=True)


class StatusIncidentService(UuidTimeMixin, Base):
    """One monitored service an incident affects, and the customer-facing
    impact (ServiceState) it has on that service specifically — an incident
    can list several of these, so e.g. a Stripe outage can mark Billing &
    Subscriptions "Major Outage" while leaving other services untouched.
    See status_aggregation.service_states_from_impacts for how several
    concurrently-active incidents against the same service combine (highest
    severity wins)."""

    __tablename__ = "status_incident_services"
    __table_args__ = (UniqueConstraint("incident_id", "service", name="uq_incident_service"),)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_incidents.id", ondelete="CASCADE"), index=True
    )
    service: Mapped[str] = mapped_column(String(40))
    impact: Mapped[ServiceState] = mapped_column(
        Enum(
            ServiceState,
            name="service_state",
            values_callable=lambda enum: [item.value for item in enum],
            create_type=False,
        )
    )


class StatusIncidentUpdate(UuidTimeMixin, Base):
    """One entry in an incident's append-only public timeline (see the
    task's worked example: Investigating -> Identified -> Monitoring ->
    Resolved, each with its own message and timestamp). `occurred_at` is
    the publicly-displayed time of the update — administrator-editable
    (e.g. to backdate an update recorded after the fact) — while
    UuidTimeMixin's `created_at` is when the row itself was written, for
    audit purposes only."""

    __tablename__ = "status_incident_updates"
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_incidents.id", ondelete="CASCADE"), index=True
    )
    lifecycle_state: Mapped[IncidentLifecycleState] = mapped_column(
        Enum(
            IncidentLifecycleState,
            name="incident_lifecycle_state",
            values_callable=lambda enum: [item.value for item in enum],
            create_type=False,
        )
    )
    message: Mapped[str] = mapped_column(String(1000))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # NULL for an update written by automated monitoring.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="RESTRICT")
    )


class OperationalHeartbeat(Base):
    __tablename__ = "operational_heartbeats"
    service: Mapped[str] = mapped_column(String(40), primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    safe_detail: Mapped[str | None] = mapped_column(String(300))


# --- Automated service monitoring ---------------------------------------------
# See mykhaya/monitoring/ and docs/architecture/service-monitoring.md. Every row
# lives in the environment's own database, so DEV and PROD monitoring never mix.


class MonitorComponent(Base):
    """One monitored component (a single health check): its operator-editable
    configuration plus its persisted current state. Rows are created from the
    code catalogue (mykhaya.monitoring.catalogue) on the first monitoring cycle;
    afterwards only configuration columns are editable from PCC. State survives
    restarts because it is read back from here, never rebuilt in memory."""

    __tablename__ = "monitor_components"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    interval_seconds: Mapped[int] = mapped_column(Integer)
    timeout_seconds: Mapped[int] = mapped_column(Integer)
    failure_threshold: Mapped[int] = mapped_column(Integer)
    recovery_threshold: Mapped[int] = mapped_column(Integer)
    public_visible: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # "critical" | "warning" | "info": drives both the public impact of an
    # Unavailable state and whether administrators are emailed.
    severity: Mapped[str] = mapped_column(String(20))
    # healthy | degraded | unavailable | unknown | not_applicable
    state: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")
    # verified | limited: how much a success actually proves (see catalogue).
    confidence: Mapped[str | None] = mapped_column(String(20))
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    consecutive_successes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # When the check last ran at all (including a monitor error).
    last_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the check last produced a conclusive result. Freshness is judged
    # from this, so a check that keeps erroring goes stale and becomes Unknown.
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_latency_ms: Mapped[int | None] = mapped_column(Integer)
    last_failure_category: Mapped[str | None] = mapped_column(String(40))
    # Sanitised operator-facing text only (never a raw exception, URL with
    # credentials, header or response body). Never returned by /status.
    last_failure_detail: Mapped[str | None] = mapped_column(String(300))
    state_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # DEV-only controlled fault injection: while set and in the future, the
    # runner records a simulated failure instead of running the real check.
    # Refused in production by the PCC endpoint.
    simulate_failure_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulate_failure_severity: Mapped[str | None] = mapped_column(String(20))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class MonitorObservation(Base):
    """One check execution. Detailed history, purged after ~90 days."""

    __tablename__ = "monitor_observations"
    __table_args__ = (Index("ix_monitor_observations_component", "component_key", "observed_at"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    component_key: Mapped[str] = mapped_column(
        ForeignKey("monitor_components.key", ondelete="CASCADE")
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # success | failure | monitor_error | not_applicable
    outcome: Mapped[str] = mapped_column(String(20))
    # For a failure: the state the check asked for (degraded | unavailable).
    failure_severity: Mapped[str | None] = mapped_column(String(20))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    failure_category: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(300))
    # scheduled | manual (an administrator's on-demand run) | simulated (DEV
    # fault injection) | watchdog (the worker's monitor-the-monitor check).
    trigger: Mapped[str] = mapped_column(
        String(20), default="scheduled", server_default="scheduled"
    )


class MonitorTransition(Base):
    """A confirmed state change of one component: the durable record the
    alerting and automatic public-incident logic hangs off."""

    __tablename__ = "monitor_transitions"
    __table_args__ = (Index("ix_monitor_transitions_component", "component_key", "occurred_at"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    component_key: Mapped[str] = mapped_column(
        ForeignKey("monitor_components.key", ondelete="CASCADE")
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    from_state: Mapped[str] = mapped_column(String(20))
    to_state: Mapped[str] = mapped_column(String(20))
    consecutive_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failure_category: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(300))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_incidents.id", ondelete="SET NULL")
    )


class MonitorOverride(UuidTimeMixin, Base):
    """An administrator's audited, expiring override of automated public
    reporting for one public service key. `forced_state` NULL means
    "suppress": automated observations stop affecting the public page for
    that service and no automated incident is opened (manual incidents still
    apply). A non-NULL forced_state publishes that state regardless of
    monitoring."""

    __tablename__ = "monitor_overrides"
    service_key: Mapped[str] = mapped_column(String(60), index=True)
    forced_state: Mapped[str | None] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(String(500))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="RESTRICT")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class MonitorAlert(Base):
    """One administrator alert raised by monitoring. Email deliveries are
    ordinary NotificationDelivery rows (idempotency key prefix
    ``monitoring_alert:<id>:``) so they inherit the outbox's durable retry and
    appear in PCC's existing delivery diagnostics. `dedupe_key` is unique, so
    two runners racing on the same transition can never raise it twice."""

    __tablename__ = "monitor_alerts"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_monitor_alerts_dedupe_key"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    dedupe_key: Mapped[str] = mapped_column(String(200))
    component_key: Mapped[str | None] = mapped_column(
        ForeignKey("monitor_components.key", ondelete="SET NULL"), index=True
    )
    transition_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("monitor_transitions.id", ondelete="SET NULL")
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_incidents.id", ondelete="SET NULL")
    )
    # degraded | unavailable | recovered | monitoring_stale | monitoring_recovered
    kind: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(String(1000))
    # Why no email was sent (cooldown, alerting disabled, no recipients, info
    # severity). NULL when emails were queued.
    suppressed_reason: Mapped[str | None] = mapped_column(String(100))
    recipient_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


# --- Notification Engine -----------------------------------------------------
# Every channel (email/push/in-app) and every future notification-producing
# module (calendar, household routines, birthdays, invitations, ...) shares
# this schema. See mykhaya/notifications/engine.py and
# docs/architecture/notification-engine.md.


class NotificationChannel(StrEnum):
    email = "email"
    push = "push"
    in_app = "in_app"


class NotificationDeliveryStatus(StrEnum):
    queued = "queued"
    sent = "sent"
    failed = "failed"
    cancelled = "cancelled"
    # Suppressed because the recipient User or target Group had gone
    # inactive (Disabled/Archived) by dispatch time — a policy decision,
    # never retried, and distinct from `cancelled` (device/address is
    # permanently invalid). See mykhaya.notifications.lifecycle and
    # mykhaya.worker's _process_push/_process_native_push/_process_email.
    skipped = "skipped"


class LockScreenPreviewLevel(StrEnum):
    full = "full"
    title_only = "title_only"
    hidden = "hidden"


class BriefingDays(StrEnum):
    daily = "daily"
    weekdays = "weekdays"


class RoutineReminderTiming(StrEnum):
    evening_before = "evening_before"
    same_day = "same_day"
    both = "both"


class RoutineScope(StrEnum):
    """Personal: owned by exactly one member, notifications go only to that owner.
    Household: Home-level, notifications go to explicit HouseholdRoutineMember
    assignees or (if none) the whole household. See
    docs/architecture/notification-engine.md and mykhaya.notifications.routines."""

    personal = "personal"
    household = "household"


class PushSubscription(UuidTimeMixin, Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = (Index("ix_push_subscriptions_user", "user_id", "disabled_at"),)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh_key: Mapped[str] = mapped_column(String(255))
    auth_key: Mapped[str] = mapped_column(String(255))
    device_label: Mapped[str | None] = mapped_column(String(120))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_reason: Mapped[str | None] = mapped_column(String(200))


class NativePushDisabledSource(StrEnum):
    """Who/what most recently disabled a NativePushDevice row — distinct from
    the free-text, human-readable `disabled_reason`. Exists specifically so
    register_native_device()'s upsert can tell a Platform-Admin-initiated
    disable apart from an ordinary provider rejection or consumer logout: the
    former must never be silently cleared by the app's own next natural
    re-registration, while the latter two are expected to reactivate (see
    that function's own comment, and docs/architecture/notification-engine.md).
    Nullable on the row — existing rows disabled before this column existed
    have no recorded source and are treated the same as `provider`/`user`
    (i.e. eligible to reactivate), never as `platform_admin`."""

    provider = "provider"
    user = "user"
    platform_admin = "platform_admin"


class NativePushDevice(UuidTimeMixin, Base):
    """Authenticated native APNs/FCM registration, separate from Web Push keys."""

    __tablename__ = "native_push_devices"
    __table_args__ = (
        CheckConstraint(
            "apns_environment IN ('sandbox', 'production') OR apns_environment IS NULL",
            name="ck_native_push_devices_apns_environment",
        ),
        Index(
            "uq_native_push_device_legacy_installation",
            "platform",
            "installation_id",
            unique=True,
            postgresql_where=text("apns_environment IS NULL"),
        ),
        Index(
            "uq_native_push_device_environment",
            "platform",
            "installation_id",
            "apns_environment",
            unique=True,
            postgresql_where=text("apns_environment IS NOT NULL"),
        ),
        Index("ix_native_push_devices_user", "user_id", "disabled_at"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    platform: Mapped[str] = mapped_column(String(20))
    token: Mapped[str] = mapped_column(String(512))
    installation_id: Mapped[str] = mapped_column(String(128))
    apns_environment: Mapped[str | None] = mapped_column(String(10))
    device_label: Mapped[str | None] = mapped_column(String(120))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_reason: Mapped[str | None] = mapped_column(String(200))
    disabled_source: Mapped[NativePushDisabledSource | None] = mapped_column(
        Enum(NativePushDisabledSource, name="native_push_disabled_source")
    )


class Notification(UuidTimeMixin, Base):
    """In-app notification centre row."""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_recipient_created", "recipient_user_id", "created_at"),
    )
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("groups.id", ondelete="SET NULL"))
    notification_type: Mapped[str] = mapped_column(String(100), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(500))
    related_entity_type: Mapped[str | None] = mapped_column(String(50))
    related_entity_id: Mapped[uuid.UUID | None]
    deep_link: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationDelivery(Base):
    """One row per recipient per channel per attempt-group — the diagnostics/timeline
    backbone. A single OutboxEvent can fan out to many rows (e.g. push to N devices)."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        Index("ix_notification_deliveries_attempted", "attempted_at"),
        Index("ix_notification_deliveries_recipient", "recipient_user_id", "channel"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    channel: Mapped[NotificationChannel] = mapped_column(
        Enum(NotificationChannel, name="notification_channel")
    )
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    notification_type: Mapped[str] = mapped_column(String(100), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(300), unique=True)
    outbox_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("outbox_events.id", ondelete="SET NULL")
    )
    push_subscription_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("push_subscriptions.id", ondelete="SET NULL")
    )
    native_push_device_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("native_push_devices.id", ondelete="SET NULL")
    )
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[NotificationDeliveryStatus] = mapped_column(
        Enum(NotificationDeliveryStatus, name="notification_delivery_status"),
        default=NotificationDeliveryStatus.queued,
        server_default=NotificationDeliveryStatus.queued.value,
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sanitised_failure_reason: Mapped[str | None] = mapped_column(String(300))
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    used_template_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )


class UserThemePreference(UuidTimeMixin, Base):
    """One person's own app-theme choice — personal, never Home-owned.

    No row means Classic with seasonal themes off. A selection records the
    occurrence of the theme it was made in (selection_starts_on inclusive,
    selection_ends_on exclusive), so it lapses with that occurrence and is
    never revived in a later season. See mykhaya.themes.apply_change."""

    __tablename__ = "user_theme_preferences"
    __table_args__ = (
        CheckConstraint(
            "selected_theme IS NULL OR seasonal_themes_enabled",
            name="ck_user_theme_selection_requires_seasonal",
        ),
        CheckConstraint(
            "(selected_theme IS NULL AND selected_at IS NULL "
            "AND selection_starts_on IS NULL AND selection_ends_on IS NULL) "
            "OR (selected_theme IS NOT NULL AND selected_at IS NOT NULL "
            "AND selection_starts_on IS NOT NULL)",
            name="ck_user_theme_selection_complete",
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    seasonal_themes_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    selected_theme: Mapped[str | None] = mapped_column(String(40))
    selected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    selection_starts_on: Mapped[date | None] = mapped_column(Date)
    selection_ends_on: Mapped[date | None] = mapped_column(Date)
    # The Home whose seasonal-themes entitlement authorised the selection.
    # The choice applies in any Home where the person is currently entitled;
    # this column only identifies a genuine loss of entitlement in the
    # authorising Home (which clears the choice) as opposed to viewing an
    # ineligible Home (which shows Classic and keeps it). SET NULL on Home
    # deletion.
    selection_home_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"), index=True
    )
    # When the person last set seasonal_themes_enabled themselves. A row
    # with the switch off and this set means "explicitly switched off", which
    # automatic activation always respects; null means never set.
    seasonal_themes_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSeasonalThemeState(UuidTimeMixin, Base):
    """One person's state for one seasonal occurrence of one theme.

    Keyed by (person, theme, first day of the season), so each theme and each
    year is independent: recording one can never overwrite or invalidate
    another, and next year starts clean. Holds only the person's own seasonal
    decisions, never their theme choice (user_theme_preferences):

    * opted_out_at: they returned to Classic during automatic activation,
      which then stays off for the rest of that season;
    * welcomed_at: they acknowledged the seasonal welcome, which is then not
      shown again on any device.

    PCC disabling or re-enabling the theme never touches these rows."""

    __tablename__ = "user_seasonal_theme_states"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "theme_key", "season_starts_on", name="uq_user_seasonal_theme_state"
        ),
        CheckConstraint(
            f"theme_key IN {APP_THEME_KEYS_SQL}", name="ck_user_seasonal_theme_states_key"
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    theme_key: Mapped[str] = mapped_column(String(40))
    season_starts_on: Mapped[date] = mapped_column(Date)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    welcomed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSeasonalWelcomeAcknowledgement(UuidTimeMixin, Base):
    """One person's acknowledgement of one reissued seasonal welcome.

    Identified by theme, seasonal occurrence and announcement revision, so an
    acknowledgement can never stand for another season's announcement or a
    later revision. Revision 0 (the original welcome) is acknowledged by
    UserSeasonalThemeState.welcomed_at instead and never appears here.
    Add-only: nothing updates or deletes a row except the person's own
    account deletion or anonymisation. Environment-local for Home Migration."""

    __tablename__ = "user_seasonal_welcome_acknowledgements"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "theme_key",
            "season_starts_on",
            "revision",
            name="uq_user_seasonal_welcome_acknowledgement",
        ),
        CheckConstraint(
            f"theme_key IN {APP_THEME_KEYS_SQL}", name="ck_user_seasonal_welcome_ack_key"
        ),
        CheckConstraint("revision >= 1", name="ck_user_seasonal_welcome_ack_revision"),
        # PCC's aggregate count of the current revision's acknowledgements.
        Index("ix_user_seasonal_welcome_ack_revision", "theme_key", "season_starts_on", "revision"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    theme_key: Mapped[str] = mapped_column(String(40))
    season_starts_on: Mapped[date] = mapped_column(Date)
    revision: Mapped[int] = mapped_column(Integer)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserSeasonalEnablementGrant(UuidTimeMixin, Base):
    """One person included in PCC's one-time "Enable for all eligible users"
    action for seasonal themes (ADR 0015 amendment, Owner 2026-12-08).

    Written only by that action, for people who had switched seasonal themes
    off themselves and were entitled to them in at least one Home at that
    moment. It overrides that historical switch-off only while `action_id`
    is the action currently recorded in the seasonal themes enablement
    policy (platform_settings), and never a decision made after the action.
    It confers no entitlement: every evaluation still requires
    `seasonal_themes.enabled` in the active Home. Seasonal themes only; it
    has no meaning for any other kind of theme.

    At most one per person: a new action or a return to User controlled
    deletes the earlier action's rows in the same transaction (the audit log
    keeps the history). Environment-local, never transferred by Home
    Migration; deleted with the account and on anonymisation."""

    __tablename__ = "user_seasonal_enablement_grants"
    __table_args__ = (
        # Also the index for the one lookup a consumer evaluation makes.
        UniqueConstraint("user_id", name="uq_user_seasonal_enablement_grants_user_id"),
        Index("ix_user_seasonal_enablement_grants_action_id", "action_id"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    action_id: Mapped[uuid.UUID] = mapped_column()


class NotificationPreferences(UuidTimeMixin, Base):
    __tablename__ = "notification_preferences"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    push_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    in_app_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Default off, unlike push_enabled/in_app_enabled — email is an explicit opt-in
    # "also send me an email" channel for optional notification types, not a third
    # always-on channel that would triple send volume for every reminder/briefing/
    # routine/birthday. MANDATORY_EMAIL_TYPES (verification, reset, invitation) always
    # send by email regardless of this toggle. See docs/architecture/notification-engine.md.
    email_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    event_reminders_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    # Calendar settings are intentionally stored with the existing per-user
    # notification preferences record so they remain scoped to the signed-in
    # person rather than to a Home or shared calendar.
    #
    # The two default-reminder toggles are opt-in (False), for new rows and — via the
    # server default in migration 0106 — for every existing row: nobody starts receiving
    # extra Calendar notifications because of a deploy. event_reminders_enabled (below)
    # is a different thing: the category switch for reminders an event sets for itself.
    default_event_reminder_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    default_event_reminder_minutes: Mapped[int] = mapped_column(
        Integer, default=30, server_default="30"
    )
    all_day_reminder_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    all_day_reminder_time: Mapped[time] = mapped_column(
        Time, default=time(9, 0), server_default="09:00:00"
    )
    default_calendar_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("home_calendars.id", ondelete="SET NULL"), nullable=True
    )
    week_starts_on: Mapped[str] = mapped_column(
        String(9), default="monday", server_default="monday"
    )
    show_declined_events: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    event_invitations_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    event_changes_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    household_reminders_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    list_assignments_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    wishlist_sharing_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    daily_briefing_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    briefing_time: Mapped[time] = mapped_column(
        Time, default=time(7, 30), server_default="07:30:00"
    )
    briefing_days: Mapped[BriefingDays] = mapped_column(
        Enum(BriefingDays, name="briefing_days"),
        default=BriefingDays.daily,
        server_default=BriefingDays.daily.value,
    )
    empty_day_briefing_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    # Daily Nudge Summary — a separate, user-configurable *morning* digest of
    # today's outstanding Routines/Reminders/To-dos. Distinct from
    # daily_briefing_enabled/briefing_time above (which is unrelated to
    # Nudges) and from the nudges_evening_* fields below (which cover the
    # end of the day, not the morning). Default ON at 07:30, per product
    # decision — see migration 0058_daily_nudge_summary.
    daily_nudge_summary_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    daily_nudge_summary_time: Mapped[time] = mapped_column(
        Time, default=time(7, 30), server_default="07:30:00"
    )
    nudges_evening_cleanup_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    nudges_evening_time: Mapped[time] = mapped_column(
        Time, default=time(20, 30), server_default="20:30:00"
    )
    nudges_day_complete_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    lock_screen_preview_level: Mapped[LockScreenPreviewLevel] = mapped_column(
        Enum(LockScreenPreviewLevel, name="lock_screen_preview_level"),
        default=LockScreenPreviewLevel.title_only,
        server_default=LockScreenPreviewLevel.title_only.value,
    )
    quiet_hours_start: Mapped[time | None] = mapped_column(Time)
    quiet_hours_end: Mapped[time | None] = mapped_column(Time)
    quiet_hours_critical_only: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )


class HouseholdRoutine(UuidTimeMixin, Base):
    __tablename__ = "household_routines"
    __table_args__ = (
        CheckConstraint("char_length(title) >= 1", name="ck_routine_title_nonempty"),
        CheckConstraint("interval_weeks >= 1", name="ck_routine_interval_weeks"),
        CheckConstraint("repeat_unit IN ('daily', 'weekly')", name="ck_routine_repeat_unit"),
        # A personal routine must have an owner to notify; a household routine's
        # recipients come from HouseholdRoutineMember/whole-household instead, so it
        # must not carry a single owner that notification targeting could mistake for
        # the recipient. See mykhaya.notifications.routines._recipients_for.
        CheckConstraint(
            "(scope = 'personal' AND owner_user_id IS NOT NULL) OR "
            "(scope = 'household' AND owner_user_id IS NULL)",
            name="ck_routine_scope_owner",
        ),
        Index("ix_routine_group_enabled", "group_id", "enabled"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(1000))
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("todo_categories.id", ondelete="SET NULL"), index=True
    )
    scope: Mapped[RoutineScope] = mapped_column(
        Enum(RoutineScope, name="routine_scope"),
        default=RoutineScope.household,
        server_default=RoutineScope.household.value,
    )
    # Set only for scope=personal — the sole notification recipient. Never trusted
    # from client input; always inferred from the authenticated actor. Distinct from
    # created_by, which is audit attribution and exists for every routine regardless
    # of scope.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    interval_weeks: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Weekly is the legacy behaviour. Daily routines keep the same anchor/date
    # bounds while using a separate unit so existing interval_weeks data remains
    # backwards compatible.
    repeat_unit: Mapped[str] = mapped_column(String(10), default="weekly", server_default="weekly")
    week_anchor_date: Mapped[date] = mapped_column(Date)
    reminder_timing: Mapped[RoutineReminderTiming] = mapped_column(
        Enum(RoutineReminderTiming, name="routine_reminder_timing"),
        default=RoutineReminderTiming.evening_before,
        server_default=RoutineReminderTiming.evening_before.value,
    )
    is_critical: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class HouseholdRoutineMember(UuidTimeMixin, Base):
    __tablename__ = "household_routine_members"
    __table_args__ = (UniqueConstraint("routine_id", "user_id", name="uq_routine_member"),)
    routine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("household_routines.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class HouseholdRoutineCompletion(UuidTimeMixin, Base):
    __tablename__ = "household_routine_completions"
    __table_args__ = (
        UniqueConstraint("routine_id", "occurrence_date", name="uq_routine_occurrence"),
    )
    routine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("household_routines.id", ondelete="CASCADE"), index=True
    )
    occurrence_date: Mapped[date] = mapped_column(Date, index=True)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReminderRepeat(StrEnum):
    """Never: a single occurrence on due_date. Daily/weekly: an occurrence every day
    (or every same-weekday week) from due_date onward, indefinitely — unlike
    HouseholdRoutine there is no interval_weeks/end_date; keep the model small
    and let `enabled=False` (or deletion) be the only way to stop a series."""

    never = "never"
    daily = "daily"
    weekly = "weekly"


class ReminderCadence(StrEnum):
    """How often an uncompleted, due occurrence re-notifies. `once` fires a single
    notification at due_time and never again for that occurrence. The other three
    keep nagging — hourly/daily/weekly — until the occurrence is completed; see
    mykhaya.notifications.standalone_reminders for exactly how a missed cadence
    window is resumed (not replayed) after downtime."""

    once = "once"
    hourly = "hourly"
    daily = "daily"
    weekly = "weekly"


class Reminder(UuidTimeMixin, Base):
    """A lightweight, standalone thing to remember — deliberately not a Routine (a
    recurring responsibility with its own reminder_timing) and not a calendar event
    reminder (attached to an Event). See docs/architecture/notification-engine.md.
    Mirrors HouseholdRoutine's scope/owner/member shape (RoutineScope is reused
    verbatim, not duplicated, via create_type=False on the `scope` column below)."""

    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("char_length(title) >= 1", name="ck_reminder_title_nonempty"),
        # Same ownership invariant as ck_routine_scope_owner: a personal reminder's
        # sole notification recipient is its owner; a household reminder's recipients
        # come from ReminderMember/whole-household instead, so it must not also carry
        # an owner that notification targeting could mistake for the recipient.
        CheckConstraint(
            "(scope = 'personal' AND owner_user_id IS NOT NULL) OR "
            "(scope = 'household' AND owner_user_id IS NULL)",
            name="ck_reminder_scope_owner",
        ),
        Index("ix_reminder_group_enabled", "group_id", "enabled"),
        # "List everything linked to this source entity" (e.g. a vehicle's
        # reminders) — see mykhaya.driveway_reminders.reminders_for_vehicle.
        Index("ix_reminder_source_type_id", "source_type", "source_id"),
        # At most one active managed reminder per (source_type, source_id,
        # source_event), except source_event='manual' which explicitly
        # supports multiples (a vehicle can have many independent manual
        # reminders) — see mykhaya.driveway_reminders.upsert_driveway_reminder.
        Index(
            "uq_reminder_source_event_active",
            "source_type",
            "source_id",
            "source_event",
            unique=True,
            postgresql_where=text(
                "source_type IS NOT NULL AND source_event <> 'manual' AND enabled = true"
            ),
        ),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(1000))
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("todo_categories.id", ondelete="SET NULL"), index=True
    )
    scope: Mapped[RoutineScope] = mapped_column(
        Enum(RoutineScope, name="routine_scope", create_type=False),
        default=RoutineScope.household,
        server_default=RoutineScope.household.value,
    )
    # Set only for scope=personal — the sole notification recipient. Never trusted
    # from client input; always inferred from the authenticated actor. See
    # HouseholdRoutine.owner_user_id, the same convention.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    due_date: Mapped[date] = mapped_column(Date)
    due_time: Mapped[time] = mapped_column(Time)
    repeat: Mapped[ReminderRepeat] = mapped_column(
        Enum(ReminderRepeat, name="reminder_repeat"),
        default=ReminderRepeat.never,
        server_default=ReminderRepeat.never.value,
    )
    cadence: Mapped[ReminderCadence] = mapped_column(
        Enum(ReminderCadence, name="reminder_cadence"),
        default=ReminderCadence.once,
        server_default=ReminderCadence.once.value,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Additive, nullable source-link (Phase 4 Driveway integration — see
    # mykhaya.driveway_reminders). All three are null for every ordinary
    # standalone reminder and are never touched by the generic reminder
    # update/create paths (ReminderCreate/ReminderUpdate have no such
    # fields) — a module-managed reminder is otherwise an entirely normal
    # Reminder row. No FK on source_id: source_type is polymorphic (only
    # "driveway" exists today), so a single column can't target one table.
    source_type: Mapped[str | None] = mapped_column(String(20))
    source_id: Mapped[uuid.UUID | None] = mapped_column()
    source_event: Mapped[str | None] = mapped_column(String(30))


class ReminderMember(UuidTimeMixin, Base):
    __tablename__ = "reminder_members"
    __table_args__ = (UniqueConstraint("reminder_id", "user_id", name="uq_reminder_member"),)
    reminder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class ReminderCompletion(UuidTimeMixin, Base):
    """One row per completed occurrence — mirrors HouseholdRoutineCompletion exactly.
    A repeating reminder's next occurrence is unaffected by completing this one;
    only the deletion of this row (uncomplete) or a fresh occurrence_date makes it
    due again."""

    __tablename__ = "reminder_completions"
    __table_args__ = (
        UniqueConstraint("reminder_id", "occurrence_date", name="uq_reminder_occurrence"),
    )
    reminder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), index=True
    )
    occurrence_date: Mapped[date] = mapped_column(Date, index=True)
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TodoCategory(UuidTimeMixin, Base):
    """A user-created, Home-scoped To-do category.

    Categories are deliberately separate from Lists and calendar labels.  They
    can be removed without removing the To-dos that reference them.
    """

    __tablename__ = "todo_categories"
    __table_args__ = (
        CheckConstraint("char_length(name) >= 1", name="ck_todo_category_name_nonempty"),
        UniqueConstraint("group_id", "name", name="uq_todo_category_home_name"),
        Index("ix_todo_category_group", "group_id"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Null for every ordinary user-created category. Set to a module name
    # (currently only "driveway") when a module auto-created this category —
    # a marker rather than name-matching, so delete-protection never depends
    # on the visible "Vehicles" label. See mykhaya.driveway_reminders and
    # routers.todos.delete_category.
    managed_source: Mapped[str | None] = mapped_column(String(20))


class Todo(UuidTimeMixin, Base):
    """A one-off action due on a calendar date; never a repeating Reminder."""

    __tablename__ = "todos"
    __table_args__ = (
        CheckConstraint("char_length(title) >= 1", name="ck_todo_title_nonempty"),
        CheckConstraint(
            "(scope = 'personal' AND owner_user_id IS NOT NULL) OR "
            "(scope = 'household' AND owner_user_id IS NULL)",
            name="ck_todo_scope_owner",
        ),
        Index("ix_todo_group_due", "group_id", "due_date"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(1000))
    scope: Mapped[RoutineScope] = mapped_column(
        Enum(RoutineScope, name="routine_scope", create_type=False),
        default=RoutineScope.household,
        server_default=RoutineScope.household.value,
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("todo_categories.id", ondelete="SET NULL"), index=True
    )
    due_date: Mapped[date] = mapped_column(Date)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class TodoMember(UuidTimeMixin, Base):
    __tablename__ = "todo_members"
    __table_args__ = (UniqueConstraint("todo_id", "user_id", name="uq_todo_member"),)
    todo_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("todos.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )


class MealType(StrEnum):
    """A saved Meal's category — deliberately the same short, closed list a
    household actually thinks in, not a cuisine/dietary taxonomy. See
    docs/architecture/meal-plans.md."""

    breakfast = "breakfast"
    lunch = "lunch"
    dinner = "dinner"
    snack = "snack"
    dessert = "dessert"
    other = "other"


class MealSlot(StrEnum):
    """Which part of the day a MealPlanEntry sits in. Deliberately narrower
    than MealType (no snack/dessert/other slot) — the planner has exactly
    three rows a day; a "dessert" or "snack" saved Meal can still be planned
    into any of them."""

    breakfast = "breakfast"
    lunch = "lunch"
    dinner = "dinner"


class Meal(UuidTimeMixin, Base):
    """A reusable household meal/recipe — the "Meals library". Soft-deleted
    (deleted_at), never hard-deleted, so an existing MealPlanEntry.meal_id
    never dangles or has to be nulled out from under a plan the household
    already made — see MealPlanEntry's own docstring."""

    __tablename__ = "meals"
    __table_args__ = (
        CheckConstraint("char_length(name) >= 1", name="ck_meal_name_nonempty"),
        Index("ix_meal_group_type", "group_id", "meal_type"),
        Index("ix_meal_group_active", "group_id", "deleted_at"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(2000))
    # A plain external reference, not an uploaded/processed asset — V1
    # deliberately doesn't add a second image-storage pipeline alongside
    # mykhaya/avatars/. See docs/architecture/meal-plans.md "Deferred".
    image_url: Mapped[str | None] = mapped_column(String(2000))
    image_key: Mapped[str | None] = mapped_column(String(64))
    meal_type: Mapped[MealType] = mapped_column(
        Enum(MealType, name="meal_type"),
        default=MealType.dinner,
        server_default=MealType.dinner.value,
    )
    prep_minutes: Mapped[int | None] = mapped_column(Integer)
    cook_minutes: Mapped[int | None] = mapped_column(Integer)
    servings: Mapped[int | None] = mapped_column(Integer)
    instructions: Mapped[str | None] = mapped_column(String(8000))
    is_favourite: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Simple free-form tags — no bespoke taxonomy/tag-management table, per
    # the explicit "avoid a complicated taxonomy system" scope decision.
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    source_url: Mapped[str | None] = mapped_column(String(2000))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MealIngredient(UuidTimeMixin, Base):
    """One line of a Meal's ingredient list. Deliberately unstructured
    beyond quantity/unit/text — no nutrition database, no ingredient
    canonicalisation (see docs/architecture/meal-plans.md "Scope
    exclusions") — this is exactly the shape "Add ingredients to list"
    needs to hand off to a list item (text, with quantity/unit folded into
    the display text) once MyKhaya has a Lists module to hand it to."""

    __tablename__ = "meal_ingredients"
    __table_args__ = (Index("ix_meal_ingredient_meal_position", "meal_id", "position"),)
    meal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meals.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Free text throughout, deliberately — "500", "g", "beef mince" but
    # equally just text="a pinch of salt" with quantity/unit both null.
    quantity: Mapped[str | None] = mapped_column(String(40))
    unit: Mapped[str | None] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(String(200))


class MealPlanEntry(UuidTimeMixin, Base):
    """A specific day's planned use of a Meal — or a one-off "quick meal"
    that never touches the reusable library (quick_meal_name; see
    docs/architecture/meal-plans.md "Quick meals"). Exactly one of
    meal_id/quick_meal_name is set, enforced below.

    `date`/`time` are deliberately plain (no timezone) — unlike
    CalendarEvent, a meal isn't an instant with a duration to convert
    across zones; it's "this Home's Tuesday dinner", read and written
    as-is, the same way HouseholdRoutine.week_anchor_date is a plain date.
    This is what keeps meal times free of the server-local timezone bugs
    the brief warns about: there is no UTC conversion to get wrong because
    none is ever performed. See docs/architecture/meal-plans.md
    "Timezone approach"."""

    __tablename__ = "meal_plan_entries"
    __table_args__ = (
        CheckConstraint(
            "(meal_id IS NOT NULL) OR (quick_meal_name IS NOT NULL)",
            name="ck_meal_plan_entry_has_meal",
        ),
        Index("ix_meal_plan_entry_group_date", "group_id", "date"),
        Index("ix_meal_plan_entry_group_active", "group_id", "deleted_at"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    meal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("meals.id", ondelete="SET NULL"), index=True
    )
    quick_meal_name: Mapped[str | None] = mapped_column(String(160))
    date: Mapped[date] = mapped_column(Date, index=True)
    meal_slot: Mapped[MealSlot] = mapped_column(Enum(MealSlot, name="meal_slot"))
    # `clock_time`, not `time`: a field literally named `time` typed as
    # `time | None` collides with Python 3.13's deferred-annotation
    # evaluation (PEP 649) — by the time the annotation resolves, the
    # class-body name `time` has already been rebound to this field's own
    # value, so `time | None` looks up the wrong `time`. A *quoted*
    # annotation doesn't fix it either (SQLAlchemy/pydantic's resolvers
    # still see the class's own namespace) — the type import itself needs
    # a distinct name.
    time: Mapped[clock_time | None] = mapped_column(Time)
    cook_member_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # "Plan leftovers for tomorrow" (an automatic linked next-day entry) is
    # deferred — see docs/architecture/meal-plans.md "Deferred". This flag
    # alone is V1, exactly as the brief allows.
    makes_leftovers: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MealPlanParticipant(UuidTimeMixin, Base):
    """Who is eating a given MealPlanEntry — member ids, never copied
    names (see docs/architecture/meal-plans.md "Eating members"). A
    membership being removed later leaves this row pointing at a real but
    no-longer-active user_id; readers resolve it against active
    membership and simply omit a no-longer-active participant rather than
    erroring — the same fail-safe-not-corrupting behaviour
    CalendarEventMember already relies on elsewhere in this codebase."""

    __tablename__ = "meal_plan_participants"
    __table_args__ = (
        UniqueConstraint("meal_plan_entry_id", "user_id", name="uq_meal_plan_participant"),
    )
    meal_plan_entry_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meal_plan_entries.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class HouseholdList(UuidTimeMixin, Base):
    """A shared household list — groceries, packing, to-dos, and (via Meal
    Plans' "Add ingredients to list") a meal's ingredients. Deliberately
    generic, not meal- or shopping-specific: this is MyKhaya's one Lists
    primitive, reused by any module that needs "put some items on a shared
    list" rather than each module growing its own. Soft-deleted, matching
    Meal's pattern, so nothing else has to null out a reference to it."""

    __tablename__ = "household_lists"
    __table_args__ = (
        CheckConstraint("char_length(name) >= 1", name="ck_household_list_name_nonempty"),
        Index("ix_household_list_group_active", "group_id", "deleted_at"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    # A presentation helper only — one of mykhaya.schemas.LIST_ICONS, or
    # None. No category-administration table; adding a new preset is a code
    # change, not a data migration.
    icon: Mapped[str | None] = mapped_column(String(20))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    scope: Mapped[str] = mapped_column(
        Enum("personal", "household", name="routine_scope", create_type=False),
        default="household",
        server_default="household",
        nullable=False,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("list_templates.id", ondelete="SET NULL"), index=True
    )
    source_template_name: Mapped[str | None] = mapped_column(String(160))


class ListTemplate(UuidTimeMixin, Base):
    """A reusable, Home-scoped definition for creating independent Lists."""

    __tablename__ = "list_templates"
    __table_args__ = (
        CheckConstraint("char_length(name) >= 1", name="ck_list_template_name_nonempty"),
        Index("ix_list_template_home_scope_active", "group_id", "scope", "archived_at"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(String(500))
    scope: Mapped[RoutineScope] = mapped_column(
        Enum(RoutineScope, name="routine_scope", create_type=False)
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ListTemplateSection(UuidTimeMixin, Base):
    __tablename__ = "list_template_sections"
    __table_args__ = (
        Index("ix_list_template_section_template_position", "template_id", "position"),
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("list_templates.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ListTemplateItem(UuidTimeMixin, Base):
    __tablename__ = "list_template_items"
    __table_args__ = (Index("ix_list_template_item_section_position", "section_id", "position"),)
    section_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("list_template_sections.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class HouseholdListSection(UuidTimeMixin, Base):
    """A copied section on a generated List; nullable for legacy Lists."""

    __tablename__ = "household_list_sections"
    __table_args__ = (Index("ix_household_list_section_list_position", "list_id", "position"),)
    list_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("household_lists.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class HouseholdListItem(UuidTimeMixin, Base):
    """One line on a HouseholdList. Text plus a checked-off flag remains the
    normal path — quantity/note/assignment are all optional additions for
    Lists V1 (see docs/architecture/lists.md), layered on without disturbing
    how Meal Plans' "Add ingredients to list" already writes items: a meal
    ingredient still folds straight into `text` ("500 g beef mince"), never
    into `quantity` — see mykhaya.routers.meal_plans.add_ingredients_to_list.
    Hard-deleted on removal: unlike a Meal or a MealPlanEntry, nothing else
    ever references a list item by id, so there's no dangling-reference risk
    to guard against."""

    __tablename__ = "household_list_items"
    __table_args__ = (
        CheckConstraint("char_length(text) >= 1", name="ck_household_list_item_text_nonempty"),
        Index("ix_household_list_item_list_position", "list_id", "position"),
        Index("ix_household_list_item_list_checked", "list_id", "is_checked"),
    )
    list_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("household_lists.id", ondelete="CASCADE"), index=True
    )
    section_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("household_list_sections.id", ondelete="SET NULL"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    text: Mapped[str] = mapped_column(String(200))
    # A separate, optional multiplier-style quantity ("2 × Milk") for
    # manually-added items — distinct from a Meal ingredient's quantity,
    # which stays folded into `text` and never touches this column.
    quantity: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(500))
    assigned_member_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    is_checked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


# --- Wishlists ---------------------------------------------------------------
# A per-person module, not shared household structure like Meals/Lists: each
# Wishlist has exactly one owner (owner_user_id), and the owner must never be
# able to learn whether one of their own items has been reserved or bought —
# see routers.wishlists for the server-side enforcement of that rule. Other
# household members (and people outside the Home, via WishlistShare) can view
# and reserve/buy items but cannot edit the owner's wishlist/items unless
# they are the owner or a home_admin.


class WishlistOccasion(StrEnum):
    birthday = "birthday"
    christmas = "christmas"
    general = "general"
    other = "other"


class WishlistReservationStatus(StrEnum):
    reserved = "reserved"
    bought = "bought"


class WishlistReservationActorType(StrEnum):
    # A signed-in MyKhaya user — either a fellow member of the same Home, or
    # someone the wishlist was explicitly shared with from another Home.
    member = "member"
    # Someone accessing via a guest WishlistShare link + PIN, with no
    # MyKhaya account at all.
    guest = "guest"


class WishlistShareType(StrEnum):
    mykhaya_user = "mykhaya_user"
    guest = "guest"


class Wishlist(UuidTimeMixin, Base):
    __tablename__ = "wishlists"
    __table_args__ = (
        CheckConstraint("char_length(title) >= 1", name="ck_wishlist_title_nonempty"),
        Index("ix_wishlist_home_owner", "home_id", "owner_user_id"),
        Index("ix_wishlist_home_active", "home_id", "deleted_at"),
        Index("ix_wishlist_home_visible", "home_id", "home_visible"),
    )
    home_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    # A User, not a Membership — matches the existing convention for "which
    # person" references elsewhere (e.g. MealPlanEntry.cook_member_id,
    # HouseholdListItem.assigned_member_id both target users.id). A managed
    # Child is a normal User row, so this works for a Child-owned wishlist
    # too (see routers.wishlists for who may create one on a Child's behalf).
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    occasion: Mapped[WishlistOccasion] = mapped_column(
        Enum(
            WishlistOccasion,
            name="wishlist_occasion",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    occasion_date: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Private by default (non-negotiable — see routers.wishlists' module
    # docstring and the product brief this implements). Only when the owner
    # explicitly flips this on does "any same-Home member with
    # wishlists_view" become a valid access path (routers.wishlists'
    # _resolve_non_owner_access) — fully independent of, and combinable
    # with, per-recipient WishlistShare rows: toggling this never revokes a
    # share, and revoking a share never touches this.
    home_visible: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WishlistItem(UuidTimeMixin, Base):
    __tablename__ = "wishlist_items"
    __table_args__ = (
        CheckConstraint("char_length(name) >= 1", name="ck_wishlist_item_name_nonempty"),
        CheckConstraint("quantity >= 1", name="ck_wishlist_item_quantity_positive"),
        Index("ix_wishlist_item_wishlist_position", "wishlist_id", "sort_order"),
    )
    wishlist_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("wishlists.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(2000))
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    note: Mapped[str | None] = mapped_column(String(500))
    image_url: Mapped[str | None] = mapped_column(String(2000))
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WishlistShare(UuidTimeMixin, Base):
    """One recipient's access to a wishlist — never a single global public
    link (see routers.wishlists' link generation, which is always scoped to
    one WishlistShare row). The share's own `id` is what the public/guest
    token is derived from (security.derived_token, the same HMAC-signed,
    non-sequential scheme invitation links already use) rather than storing
    a second token column — decoding the token yields this row's id and
    nothing else, so a compromised token exposes no wishlist/home/member id."""

    __tablename__ = "wishlist_shares"
    __table_args__ = (
        Index("ix_wishlist_share_wishlist_active", "wishlist_id", "revoked_at"),
        Index("ix_wishlist_share_recipient_user", "recipient_user_id"),
    )
    wishlist_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("wishlists.id", ondelete="CASCADE"), index=True
    )
    recipient_name: Mapped[str] = mapped_column(String(100))
    recipient_email: Mapped[str | None] = mapped_column(String(320))
    # Populated only for share_type == mykhaya_user, once the sharer confirms
    # sharing with that existing MyKhaya account (see routers.wishlists'
    # lookup-by-email step, which never auto-shares just because an account
    # was found).
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    share_type: Mapped[WishlistShareType] = mapped_column(
        Enum(
            WishlistShareType,
            name="wishlist_share_type",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    # Guest shares only — a short numeric PIN, hashed with the same pwdlib
    # hasher used for managed-Child sign-in PINs (security.password_hash),
    # never stored in plaintext. Rate-limited at the verification endpoint,
    # not compensated for by a stronger hash — see routers.wishlists.
    pin_hash: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WishlistGuestSession(UuidTimeMixin, Base):
    """A short-lived, revocable access grant for one guest browser, issued
    after successful link + PIN verification — deliberately not a normal
    MyKhaya Session (that table is keyed to a real User; a guest has none).
    Mirrors the same shape/spirit (hashed bearer token in an HttpOnly/Secure
    cookie, a expiry, immediate revocation by deleting the row) without
    reusing a table built around a different identity model."""

    __tablename__ = "wishlist_guest_sessions"
    __table_args__ = (Index("ix_wishlist_guest_session_share", "share_id"),)
    share_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("wishlist_shares.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WishlistItemReservation(UuidTimeMixin, Base):
    """At most one row per item (uq_wishlist_item_reservation) — "Available"
    is simply the absence of a row, and releasing a reservation deletes it
    outright rather than soft-marking it, so re-reservation is a plain
    insert. Never joined into any response the wishlist's own owner can
    read — see routers.wishlists' privacy filtering, applied at the query/
    serialization layer, not hidden client-side."""

    __tablename__ = "wishlist_item_reservations"
    __table_args__ = (UniqueConstraint("wishlist_item_id", name="uq_wishlist_item_reservation"),)
    wishlist_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("wishlist_items.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[WishlistReservationStatus] = mapped_column(
        Enum(
            WishlistReservationStatus,
            name="wishlist_reservation_status",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    actor_type: Mapped[WishlistReservationActorType] = mapped_column(
        Enum(
            WishlistReservationActorType,
            name="wishlist_reservation_actor_type",
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_share_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("wishlist_shares.id", ondelete="SET NULL")
    )
    # A display name captured at reservation time ("Grandad", "Megan") —
    # kept even if the underlying share/user later changes, so "Reserved by
    # ..." never has to re-resolve a live identity to render.
    buyer_display_name: Mapped[str] = mapped_column(String(100))


class PlatformPushSettings(UuidTimeMixin, Base):
    """Platform-Admin-managed Web Push (VAPID) configuration. Single row; app logic
    enforces that. Same environment-wins precedence model as PlatformSmtpSettings."""

    __tablename__ = "platform_push_settings"
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    vapid_public_key: Mapped[str | None] = mapped_column(Text)
    encrypted_vapid_private_key: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(String(320))
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class StripeMode(StrEnum):
    test = "test"
    live = "live"


class PlatformStripeSettings(UuidTimeMixin, Base):
    """Platform-Admin-managed Stripe configuration. Single row; app logic enforces
    that. Unlike PlatformSmtpSettings/PlatformPushSettings, this row — once
    `enabled` — takes precedence *over* the MYKHAYA_STRIPE_* environment
    variables, not the other way round; see mykhaya.billing.config.resolve_stripe_config
    and docs/architecture/platform-control-centre.md#stripe-configuration-precedence.

    Test and Live credentials are stored in entirely separate columns so switching
    `mode` can never mix them, and each mode's secret/webhook columns are encrypted
    independently (mykhaya.secrets_crypto.encrypt_stripe_secret) — this migration
    only creates the ciphertext columns, it never writes a plaintext value.
    """

    __tablename__ = "platform_stripe_settings"
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    acquisition_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    family_signups_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    ultimate_signups_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    mode: Mapped[StripeMode] = mapped_column(
        Enum(
            StripeMode,
            name="stripe_mode",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=StripeMode.test,
        server_default=StripeMode.test.value,
    )
    test_publishable_key: Mapped[str | None] = mapped_column(String(200))
    encrypted_test_secret_key: Mapped[str | None] = mapped_column(Text)
    encrypted_test_webhook_secret: Mapped[str | None] = mapped_column(Text)
    test_family_monthly_price_id: Mapped[str | None] = mapped_column(String(200))
    test_family_annual_price_id: Mapped[str | None] = mapped_column(String(200))
    test_ultimate_monthly_price_id: Mapped[str | None] = mapped_column(String(200))
    test_ultimate_annual_price_id: Mapped[str | None] = mapped_column(String(200))
    live_publishable_key: Mapped[str | None] = mapped_column(String(200))
    encrypted_live_secret_key: Mapped[str | None] = mapped_column(Text)
    encrypted_live_webhook_secret: Mapped[str | None] = mapped_column(Text)
    live_family_monthly_price_id: Mapped[str | None] = mapped_column(String(200))
    live_family_annual_price_id: Mapped[str | None] = mapped_column(String(200))
    live_ultimate_monthly_price_id: Mapped[str | None] = mapped_column(String(200))
    live_ultimate_annual_price_id: Mapped[str | None] = mapped_column(String(200))
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class StripeWebhookIpSecurityMode(StrEnum):
    monitoring = "monitoring"
    enforcement = "enforcement"


class StripeWebhookIpSecuritySettings(UuidTimeMixin, Base):
    """Environment-local Stripe webhook source-IP policy.

    The row is deliberately separate from Stripe credentials: DEV and PROD have
    independent databases/configuration, and changing this policy must never
    change Stripe mode or signing-secret selection.
    """

    __tablename__ = "stripe_webhook_ip_security_settings"
    mode: Mapped[StripeWebhookIpSecurityMode] = mapped_column(
        Enum(
            StripeWebhookIpSecurityMode,
            name="stripe_webhook_ip_security_mode",
            values_callable=lambda enum: [item.value for item in enum],
        ),
        default=StripeWebhookIpSecurityMode.monitoring,
        server_default=StripeWebhookIpSecurityMode.monitoring.value,
    )
    trusted_ips: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    last_sync_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_error: Mapped[str | None] = mapped_column(String(500))
    blocked_request_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class NotificationTemplate(UuidTimeMixin, Base):
    """Override-only: trusted default copy lives in code
    (mykhaya/notifications/default_templates.py). A row here exists only once a Platform
    Admin has customised that template_type/channel; deleting the row resets to default."""

    __tablename__ = "notification_templates"
    __table_args__ = (
        UniqueConstraint("template_type", "channel", name="uq_template_type_channel"),
    )
    template_type: Mapped[str] = mapped_column(String(60), index=True)
    channel: Mapped[NotificationChannel] = mapped_column(
        Enum(NotificationChannel, name="notification_template_channel")
    )
    subject: Mapped[str | None] = mapped_column(String(200))
    body_text: Mapped[str | None] = mapped_column(Text)
    body_html: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Which mykhaya.notifications.default_templates.DEFAULT_TEMPLATE_VERSION this
    # override was saved against — lets a future admin UI flag "the built-in wording
    # has changed since you customised this" without diffing text.
    based_on_default_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


class NotificationTemplateRevision(Base):
    """Snapshot of the previous override, kept on every save so a bad edit is one click
    from recovery. The code default itself never needs versioning here."""

    __tablename__ = "notification_template_revisions"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    template_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("notification_templates.id", ondelete="CASCADE"), index=True
    )
    subject: Mapped[str | None] = mapped_column(String(200))
    body_text: Mapped[str | None] = mapped_column(Text)
    body_html: Mapped[str | None] = mapped_column(Text)
    replaced_by_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )


# ---------------------------------------------------------------------------
# Commercial: plans, subscriptions, entitlements. See
# docs/architecture/commercial-entitlements.md. A subscription belongs to a
# Home (Group), never to an individual user — every member inherits the
# Home's commercial capabilities, subject to their normal permissions.
# Deliberately a separate layer from FeatureKey/FeatureOverride (platform
# feature flags) and Capability (Home/user permissions): a feature can be
# globally enabled but still unavailable to a Free Home, and a Family
# subscription never grants a permission a role wouldn't otherwise have.
# ---------------------------------------------------------------------------


class SubscriptionPlan(StrEnum):
    free = "free"
    family = "family"
    # Inherits everything in `family` and adds premium modules (Budget,
    # Driveway, ...) — see PLAN_DEFINITIONS in mykhaya.entitlements.
    ultimate = "ultimate"


class SubscriptionProvider(StrEnum):
    free = "free"
    complimentary = "complimentary"
    stripe = "stripe"
    # Reserved for later phases — not implemented, not selectable via any
    # current API. Present now so the enum doesn't need a migration when
    # they arrive.
    apple = "apple"
    google = "google"


class SubscriptionStatus(StrEnum):
    """Normalised regardless of provider — mykhaya.entitlements.effective_plan
    is the single place that decides which of these count as "paying"."""

    active = "active"
    trialing = "trialing"
    past_due = "past_due"
    cancel_at_period_end = "cancel_at_period_end"
    cancelled = "cancelled"


class BillingInterval(StrEnum):
    """Monthly vs. annual are two billing intervals of the same `family`
    plan — never separate MyKhaya plans. Null on HomeSubscription for
    free/complimentary, where no billing interval applies."""

    month = "month"
    year = "year"


class HomeSubscription(UuidTimeMixin, Base):
    """One row per Home — the authoritative commercial state. Only ever
    written through mykhaya.entitlements or a privileged Platform Control
    Centre pathway; never accepts client-submitted plan/provider/status
    (see routers.groups, which never exposes these fields on ordinary Home
    update endpoints, and routers.platform's complimentary-grant endpoint,
    which is the only writer of provider=complimentary)."""

    __tablename__ = "home_subscriptions"
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), unique=True, index=True
    )
    plan: Mapped[SubscriptionPlan] = mapped_column(
        Enum(SubscriptionPlan, name="subscription_plan"),
        default=SubscriptionPlan.free,
        server_default=SubscriptionPlan.free.value,
    )
    provider: Mapped[SubscriptionProvider] = mapped_column(
        Enum(SubscriptionProvider, name="subscription_provider"),
        default=SubscriptionProvider.free,
        server_default=SubscriptionProvider.free.value,
    )
    status: Mapped[SubscriptionStatus] = mapped_column(
        Enum(SubscriptionStatus, name="subscription_status"),
        default=SubscriptionStatus.active,
        server_default=SubscriptionStatus.active.value,
    )
    # Nominally responsible member for billing/plan questions — informational only
    # in Phase 1 (no billing exists yet); not required for Free or Complimentary.
    billing_owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # External-provider metadata — meaningless for free/complimentary, populated
    # only once Stripe (Phase 3) actually creates a customer/subscription. Kept
    # minimal deliberately: Stripe remains authoritative for anything MyKhaya
    # doesn't itself need for entitlement resolution or admin visibility.
    # Unique: one Stripe Customer must never be attached to more than one Home.
    external_customer_id: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    external_subscription_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    # The exact Stripe Price this subscription is actually billed against right
    # now — never the currently-configured signup price. A later change to
    # Settings.stripe_family_*_price_id only affects new Checkout Sessions;
    # this column is how an existing subscriber's grandfathered price is known.
    external_price_id: Mapped[str | None] = mapped_column(String(255), index=True)
    billing_interval: Mapped[BillingInterval | None] = mapped_column(
        Enum(BillingInterval, name="billing_interval")
    )
    # A server-scheduled Stripe plan change. These fields are display state only;
    # Stripe remains authoritative and the webhook clears/updates them when the
    # scheduled phase becomes effective.
    pending_plan: Mapped[SubscriptionPlan | None] = mapped_column(
        Enum(SubscriptionPlan, name="subscription_plan", create_type=False)
    )
    pending_billing_interval: Mapped[BillingInterval | None] = mapped_column(
        Enum(BillingInterval, name="billing_interval", create_type=False)
    )
    pending_effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stripe_schedule_id: Mapped[str | None] = mapped_column(String(255), index=True)
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Complimentary access — a first-class MyKhaya concept, not a fake/100%-off
    # Stripe subscription. Only ever set via the Platform Control Centre.
    complimentary_reason: Mapped[str | None] = mapped_column(String(200))
    # Durable machine-readable grant source. ``founding_beta_lifetime`` is
    # intentionally distinct from ordinary PCC complimentary grants and is
    # never inferred from plan/provider values.
    complimentary_source: Mapped[str | None] = mapped_column(String(80))
    # Operator-only context (e.g. "friend of the founder, see ticket #123") —
    # never returned to household users. See routers.platform's household-facing
    # response builder, which omits this field entirely for non-admin callers.
    complimentary_note: Mapped[str | None] = mapped_column(String(1000))
    complimentary_granted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    complimentary_granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Null = never expires. Evaluated dynamically at resolution time
    # (mykhaya.entitlements.effective_plan) — no scheduler needed to "notice"
    # an expiry; the very next resolution after the timestamp passes simply
    # stops returning Family.
    complimentary_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HomeSubscriptionEvent(Base):
    """Append-only, structured commercial-state history — separate from the
    free-text metadata on AuditEvent/AdministrativeAuditEvent so a future
    billing-support investigation can query "every plan/provider/status
    transition for this Home" directly, without parsing JSON blobs. Written
    by mykhaya.entitlements.record_subscription_event alongside (not instead
    of) the normal platform_audit()/audit() call for whatever action caused
    the change."""

    __tablename__ = "home_subscription_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(60))
    from_plan: Mapped[SubscriptionPlan | None] = mapped_column(
        Enum(SubscriptionPlan, name="subscription_plan", create_type=False)
    )
    to_plan: Mapped[SubscriptionPlan | None] = mapped_column(
        Enum(SubscriptionPlan, name="subscription_plan", create_type=False)
    )
    from_provider: Mapped[SubscriptionProvider | None] = mapped_column(
        Enum(SubscriptionProvider, name="subscription_provider", create_type=False)
    )
    to_provider: Mapped[SubscriptionProvider | None] = mapped_column(
        Enum(SubscriptionProvider, name="subscription_provider", create_type=False)
    )
    from_status: Mapped[SubscriptionStatus | None] = mapped_column(
        Enum(SubscriptionStatus, name="subscription_status", create_type=False)
    )
    to_status: Mapped[SubscriptionStatus | None] = mapped_column(
        Enum(SubscriptionStatus, name="subscription_status", create_type=False)
    )
    actor_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(String(300))


class HomeEntitlementGrant(UuidTimeMixin, Base):
    """A Home-scoped commercial entitlement deliberately sponsored for a user.

    This is separate from both ``Membership`` and ``HomeSubscription``:
    membership says who belongs to a Home, while this row says whether the
    Home has chosen to share a Family capability with a particular member.
    Effective access still depends on the source Home's current subscription.
    """

    __tablename__ = "home_entitlement_grants"
    __table_args__ = (
        Index(
            "uq_home_entitlement_grant_active",
            "source_group_id",
            "recipient_user_id",
            "entitlement_key",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_home_entitlement_grant_recipient", "recipient_user_id"),
    )
    source_group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    entitlement_key: Mapped[str] = mapped_column(
        String(100), default="family", server_default="family"
    )
    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class PlatformHolidaySource(UuidTimeMixin, Base):
    """Platform-owned holiday catalogue and its last-known-good cache."""

    __tablename__ = "platform_holiday_sources"
    __table_args__ = (
        UniqueConstraint("country_code", "region_code", name="uq_holiday_source_country_region"),
        Index("ix_holiday_source_enabled", "enabled"),
    )
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    country_name: Mapped[str] = mapped_column(String(100), nullable=False)
    flag_emoji: Mapped[str] = mapped_column(String(8), nullable=False)
    region_code: Mapped[str | None] = mapped_column(String(40))
    region_name: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(500))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    sync_status: Mapped[str] = mapped_column(
        String(20),
        default=HolidaySyncStatus.warning.value,
        server_default=HolidaySyncStatus.warning.value,
    )
    last_successful_sync: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_scheduled_sync: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_error: Mapped[str | None] = mapped_column(String(500))
    last_sync_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class PlatformHolidayDate(UuidTimeMixin, Base):
    __tablename__ = "platform_holiday_dates"
    __table_args__ = (
        UniqueConstraint("source_id", "source_holiday_id", name="uq_holiday_date_source_key"),
        Index("ix_holiday_date_source_date", "source_id", "holiday_date"),
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_holiday_sources.id", ondelete="CASCADE"), nullable=False
    )
    source_holiday_id: Mapped[str] = mapped_column(String(180), nullable=False)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    observed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    source_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class HomeCalendarHighlightSettings(UuidTimeMixin, Base):
    __tablename__ = "home_calendar_highlight_settings"
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    birthdays_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class HomeHolidaySubscription(UuidTimeMixin, Base):
    __tablename__ = "home_holiday_subscriptions"
    __table_args__ = (
        UniqueConstraint("group_id", "source_id", name="uq_home_holiday_subscription"),
        Index("ix_home_holiday_subscription_home_enabled", "group_id", "enabled"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("platform_holiday_sources.id", ondelete="RESTRICT"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class HomeRetentionState(StrEnum):
    """Durable lifecycle state for Family data after paid access expires."""

    retained_free = "retained_free"
    restored = "restored"
    purge_pending = "purge_pending"
    purged = "purged"


class HomeRetentionLifecycle(UuidTimeMixin, Base):
    """One retention record created only when a Family Home actually expires.

    A missing row means no Family retention cycle has started; it deliberately
    does not backfill existing active Homes. The subscription remains the
    authority for active Family, while this row is the durable retention and
    purge state machine.
    """

    __tablename__ = "home_retention_lifecycles"
    __table_args__ = (
        UniqueConstraint("home_id", name="uq_home_retention_lifecycle_home"),
        Index("ix_home_retention_due", "state", "retention_deadline"),
    )
    home_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), unique=True, index=True
    )
    state: Mapped[HomeRetentionState] = mapped_column(
        Enum(HomeRetentionState, name="home_retention_state"),
        default=HomeRetentionState.retained_free,
        server_default=HomeRetentionState.retained_free.value,
    )
    family_expired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retention_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    purge_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HomeRetentionMembership(UuidTimeMixin, Base):
    """Restoration metadata for memberships disconnected at Family expiry."""

    __tablename__ = "home_retention_memberships"
    __table_args__ = (
        UniqueConstraint("lifecycle_id", "membership_id", name="uq_retention_membership"),
    )
    lifecycle_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("home_retention_lifecycles.id", ondelete="CASCADE"), index=True
    )
    membership_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("group_memberships.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    relationship: Mapped[HouseholdRelationship] = mapped_column(
        Enum(HouseholdRelationship, name="household_relationship", create_type=False)
    )
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PrivacyRequestType(StrEnum):
    subject_access = "subject_access"
    rectification = "rectification"
    erasure = "erasure"
    restriction = "restriction"
    objection = "objection"
    data_portability = "data_portability"
    other = "other"


class PrivacyRequestStatus(StrEnum):
    received = "received"
    identity_check = "identity_check"
    in_progress = "in_progress"
    awaiting_user = "awaiting_user"
    completed = "completed"
    declined = "declined"


class PrivacyIdentityStatus(StrEnum):
    pending = "pending"
    verified = "verified"
    failed = "failed"


class PrivacyRequest(UuidTimeMixin, Base):
    __tablename__ = "privacy_requests"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_privacy_requests_reference"),
        Index("ix_privacy_requests_status_due", "status", "due_date"),
    )
    reference: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    request_type: Mapped[PrivacyRequestType] = mapped_column(
        Enum(PrivacyRequestType, name="privacy_request_type"), nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    identity_status: Mapped[PrivacyIdentityStatus] = mapped_column(
        Enum(PrivacyIdentityStatus, name="privacy_identity_status"),
        default=PrivacyIdentityStatus.pending,
        server_default=PrivacyIdentityStatus.pending.value,
        nullable=False,
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[PrivacyRequestStatus] = mapped_column(
        Enum(PrivacyRequestStatus, name="privacy_request_status"),
        default=PrivacyRequestStatus.received,
        server_default=PrivacyRequestStatus.received.value,
        nullable=False,
    )
    assigned_administrator_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    internal_notes: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SubprocessorState(StrEnum):
    active = "active"
    inactive = "inactive"
    configuration_dependent = "configuration_dependent"


class Subprocessor(Base):
    __tablename__ = "subprocessors"
    __table_args__ = (UniqueConstraint("provider", name="uq_subprocessors_provider"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    provider: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    data_categories: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    processing_location: Mapped[str | None] = mapped_column(String(160))
    international_transfer: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    transfer_mechanism: Mapped[str | None] = mapped_column(String(300))
    dpa_status: Mapped[str | None] = mapped_column(String(80))
    privacy_url: Mapped[str | None] = mapped_column(String(500))
    state: Mapped[SubprocessorState] = mapped_column(
        Enum(SubprocessorState, name="subprocessor_state"),
        default=SubprocessorState.configuration_dependent,
        server_default=SubprocessorState.configuration_dependent.value,
        nullable=False,
    )
    last_reviewed_at: Mapped[date | None] = mapped_column(Date)
    internal_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class StripeWebhookEvent(Base):
    """Durable, transactional deduplication for Stripe webhook delivery —
    Stripe retries events, and can deliver the same event more than once even
    without a retry (see docs/architecture/commercial-entitlements.md#webhooks).
    The unique constraint on stripe_event_id, inserted in the same transaction
    as any resulting HomeSubscription mutation, is the actual safety
    mechanism — not an in-memory cache. Deliberately minimal: no full webhook
    payload is stored, only enough to dedupe and to support troubleshooting a
    failed/ignored event."""

    __tablename__ = "stripe_webhook_events"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    stripe_event_id: Mapped[str] = mapped_column(String(255), unique=True)
    event_type: Mapped[str] = mapped_column(String(100))
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"), index=True
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # "processed" | "ignored" (valid event, no handler / no material change).
    # A processing failure never reaches this table at all — see
    # StripeWebhookFailure below and the module docstring on
    # mykhaya.billing.webhooks for why (a committed row here would
    # permanently deduplicate away Stripe's retry of a failed attempt).
    outcome: Mapped[str] = mapped_column(String(20))
    # Unused by any current writer — retained only so an already-deployed
    # database column isn't dropped and recreated without cause. See
    # StripeWebhookFailure.error_message for where failure detail actually
    # lives (Phase 7).
    error_message: Mapped[str | None] = mapped_column(String(500))


class StripeWebhookFailure(Base):
    """Append-only observability log for a webhook processing *failure*
    (Phase 7) — deliberately separate from StripeWebhookEvent, which must
    stay reserved for successful dedup so a failed attempt keeps being
    retried by Stripe rather than being permanently swallowed (see
    mykhaya.billing.webhooks's module docstring). This table is never
    consulted for dedup/authorization — only for Platform Control Centre
    diagnostics (docs/architecture/commercial-entitlements.md#webhook-observability).
    The same stripe_event_id may appear here more than once if Stripe
    retries and it fails again each time — that repetition is itself a
    useful signal, not a bug."""

    __tablename__ = "stripe_webhook_failures"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    stripe_event_id: Mapped[str | None] = mapped_column(String(255), index=True)
    event_type: Mapped[str | None] = mapped_column(String(100))
    # Sanitised troubleshooting context only — never a raw Stripe payload.
    error_message: Mapped[str] = mapped_column(String(500))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class StripeBillingDiagnostic(Base):
    """Safe, durable Stripe billing stage diagnostics for Platform Control
    Centre troubleshooting. Never stores secrets, payloads, payment details,
    or customer contact data."""

    __tablename__ = "stripe_billing_diagnostics"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    source: Mapped[str] = mapped_column(String(40), index=True)
    stripe_mode: Mapped[str | None] = mapped_column(String(10))
    stage: Mapped[str] = mapped_column(String(60))
    result: Mapped[str] = mapped_column(String(20), index=True)
    stripe_event_id: Mapped[str | None] = mapped_column(String(255), index=True)
    checkout_session_id: Mapped[str | None] = mapped_column(String(255), index=True)
    stripe_customer_id: Mapped[str | None] = mapped_column(String(255))
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(255))
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"), index=True
    )
    stripe_subscription_status: Mapped[str | None] = mapped_column(String(40))
    stored_subscription_status: Mapped[str | None] = mapped_column(String(40))
    stored_plan: Mapped[str | None] = mapped_column(String(40))
    effective_plan: Mapped[str | None] = mapped_column(String(40))
    safe_error_code: Mapped[str | None] = mapped_column(String(80))
    safe_error_message: Mapped[str | None] = mapped_column(String(500))


class SupportTicket(UuidTimeMixin, Base):
    """A lightweight, MyKhaya-owned support ticket (bug report, support
    request, or feedback). MyKhaya/PCC is the system of record — email is a
    notification/communication mechanism layered on top via the existing
    Notification Engine, never the underlying store (Phase 2A decision:
    "Email is a notification/communication mechanism only").

    `reference` is a human-readable MK-#### identifier generated from a
    dedicated PostgreSQL sequence (see mykhaya.support_reference) — gaps
    from abandoned/rolled-back inserts are expected and acceptable, never
    backfilled or reused. The sequence implementation is never exposed to
    consumers; only the formatted reference is.

    PRIVACY (Phase 2A decision 5): a ticket is visible only to its own
    requester (requester_user_id == the authenticated user), never to other
    members of the same Home merely because group_id matches — group_id is
    contextual metadata only (which Home the reporter was using at the
    time), not an access-control boundary. See routers.support's consumer
    routes, which filter exclusively on requester_user_id, and
    tests/test_support_tickets.py's cross-user isolation tests.
    """

    __tablename__ = "support_tickets"
    reference: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    requester_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("groups.id", ondelete="SET NULL"), index=True
    )
    type: Mapped[SupportTicketType] = mapped_column(
        Enum(SupportTicketType, name="support_ticket_type")
    )
    status: Mapped[SupportTicketStatus] = mapped_column(
        Enum(SupportTicketStatus, name="support_ticket_status"),
        default=SupportTicketStatus.open,
        server_default=SupportTicketStatus.open.value,
        index=True,
    )
    priority: Mapped[SupportTicketPriority] = mapped_column(
        Enum(SupportTicketPriority, name="support_ticket_priority"),
        default=SupportTicketPriority.normal,
        server_default=SupportTicketPriority.normal.value,
    )
    subject: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(4000))
    source: Mapped[SupportTicketSource] = mapped_column(
        Enum(SupportTicketSource, name="support_ticket_source")
    )
    app_area: Mapped[SupportTicketAppArea | None] = mapped_column(
        Enum(SupportTicketAppArea, name="support_ticket_app_area")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL"), index=True
    )
    messages: Mapped[list["SupportTicketMessage"]] = orm_relationship(
        back_populates="ticket", cascade="all, delete-orphan"
    )
    attachments: Mapped[list["SupportTicketAttachment"]] = orm_relationship(
        back_populates="ticket", cascade="all, delete-orphan"
    )
    diagnostic: Mapped["SupportTicketDiagnostic | None"] = orm_relationship(
        back_populates="ticket", cascade="all, delete-orphan", uselist=False
    )


class SupportTicketMessage(UuidTimeMixin, Base):
    """One entry in a ticket's conversation. At most one of author_user_id /
    author_admin_id is ever set at creation time (ck_support_message_single_author)
    — author_user_id for the requester's own message, author_admin_id for an
    admin's reply; the application layer (routers.support, routers.platform_support)
    always sets exactly one on create. The constraint itself only forbids
    BOTH being set simultaneously, not requires exactly one — both columns
    are `ondelete="SET NULL"`, so a later deleted User or PlatformAdministrator
    can legitimately leave a historical message with neither set, without
    violating this constraint (see tests/test_platform_support.py's admin
    cleanup fixture, which exercises exactly this path).

    `visibility` defaults to 'requester' (shown to the ticket's own
    requester). 'internal' notes are modelled now as a structural option for
    a possible future admin-only-notes feature but are never reachable by
    any consumer-facing route: schemas.SupportTicketMessageCreate has no
    visibility field at all, so a consumer request body can never set it,
    and routers.support's message list filters visibility == requester
    unconditionally."""

    __tablename__ = "support_ticket_messages"
    __table_args__ = (
        CheckConstraint(
            "NOT (author_user_id IS NOT NULL AND author_admin_id IS NOT NULL)",
            name="ck_support_message_single_author",
        ),
    )
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True
    )
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    author_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    message: Mapped[str] = mapped_column(String(4000))
    visibility: Mapped[SupportMessageVisibility] = mapped_column(
        Enum(SupportMessageVisibility, name="support_message_visibility"),
        default=SupportMessageVisibility.requester,
        server_default=SupportMessageVisibility.requester.value,
    )
    ticket: Mapped["SupportTicket"] = orm_relationship(back_populates="messages")


class SupportTicketAttachment(UuidTimeMixin, Base):
    """Metadata only — file bytes live on disk
    (mykhaya.attachments.storage), never in Postgres, mirroring the existing
    avatar-storage architecture but via its own generic AttachmentStorage
    (avatar-specific code is deliberately not reused). storage_key is always
    a server-generated random filename (see
    mykhaya.attachments.storage.attachment_filename), never derived from
    original_filename, which is display-only and never used to build a
    filesystem path — see AttachmentStorage._path_for's matching defence in
    depth."""

    __tablename__ = "support_ticket_attachments"
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True
    )
    storage_key: Mapped[str] = mapped_column(String(120), unique=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    uploaded_by_admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("platform_administrators.id", ondelete="SET NULL")
    )
    ticket: Mapped["SupportTicket"] = orm_relationship(back_populates="attachments")


class SupportTicketDiagnostic(UuidTimeMixin, Base):
    """A strict, explicitly-modelled technical snapshot attached to a ticket
    — deliberately never an arbitrary JSON blob (Phase 2A security
    requirement). A separate table (not a JSON column on SupportTicket)
    specifically so its read access can be independently audited
    (support.diagnostics.viewed — see routers.platform_support) rather than
    being indistinguishable from reading the ticket itself.

    Every field is technical client-state metadata only — never passwords,
    tokens, cookies, or any consumer content (calendar/Nudge/list/meal/
    budget data). The API layer (schemas.SupportTicketDiagnosticSubmit,
    `extra="forbid"` via StrictModel) rejects any payload carrying an
    unrecognised key outright rather than silently stripping it, so a future
    client accidentally sending more can never succeed by surprise. One
    snapshot per ticket (ticket_id is unique) — this is a point-in-time
    "include diagnostics" attachment, not a history."""

    __tablename__ = "support_ticket_diagnostics"
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="CASCADE"), unique=True, index=True
    )
    app_version: Mapped[str | None] = mapped_column(String(40))
    build_number: Mapped[str | None] = mapped_column(String(40))
    platform: Mapped[str | None] = mapped_column(String(20))
    os_version: Mapped[str | None] = mapped_column(String(40))
    runtime: Mapped[str | None] = mapped_column(String(20))
    notification_permission: Mapped[str | None] = mapped_column(String(20))
    push_registration_state: Mapped[str | None] = mapped_column(String(20))
    api_connectivity: Mapped[str | None] = mapped_column(String(20))
    network_state: Mapped[str | None] = mapped_column(String(20))
    background_refresh_state: Mapped[str | None] = mapped_column(String(20))
    client_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    beta_programme: Mapped[str | None] = mapped_column(String(80))
    entitlement_source: Mapped[str | None] = mapped_column(String(80))
    ticket: Mapped["SupportTicket"] = orm_relationship(back_populates="diagnostic")


# ---------------------------------------------------------------------------
# Driveway — vehicle management (Ultimate-only). Phase 2 core model only:
# no documents/service/insurance/compliance sub-tables yet (later phases),
# no official-lookup provider state (Phase 5). See
# docs/architecture/commercial-entitlements.md and mykhaya.entitlements
# .PLAN_DEFINITIONS for "driveway.enabled".
# ---------------------------------------------------------------------------


class Vehicle(UuidTimeMixin, Base):
    """A Home's vehicle. Deliberately international: `country_code` (ISO
    3166-1 alpha-2, e.g. "GB", "ZA", "US") is the source of truth for which
    official lookup provider (if any) applies — see
    mykhaya.driveway.providers.VehicleLookupProvider — never a per-Group
    setting, since a household can own vehicles registered in different
    countries. A country with no provider integration still works through
    manual entry; every field below is always manually editable regardless
    of provider support.

    `owner_user_id` is the authoritative Home-member owner. The legacy
    `scope` column remains for compatibility with existing rows and is not
    part of Driveway's API contract or authorization rules. VIN visibility is
    — the column itself has no separate visibility flag; that's an API
    presentation-layer rule, not a schema one, matching the "no new
    encryption subsystem yet" Phase 1.5 decision. Never write vin/
    registration/insurance values into audit metadata or logs."""

    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint("char_length(nickname) >= 1", name="ck_vehicle_nickname_nonempty"),
        CheckConstraint("char_length(country_code) = 2", name="ck_vehicle_country_code_iso2"),
        Index("ix_vehicle_home_scope_active", "group_id", "scope", "archived_at"),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    scope: Mapped[RoutineScope] = mapped_column(
        Enum(RoutineScope, name="routine_scope", create_type=False)
    )
    nickname: Mapped[str] = mapped_column(String(120))
    make: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    colour: Mapped[str | None] = mapped_column(String(40))
    year: Mapped[int | None] = mapped_column(Integer)
    fuel_type: Mapped[str | None] = mapped_column(String(30))
    engine_size: Mapped[str | None] = mapped_column(String(20))
    # ISO 3166-1 alpha-2. Presentation-layer only decides UK-specific labels
    # ("Road tax", "MOT") from this; the concepts stay generic (registration_
    # renewal/tax_renewal/inspection) everywhere else in Driveway.
    country_code: Mapped[str] = mapped_column(String(2))
    registration: Mapped[str | None] = mapped_column(String(20))
    first_registration_date: Mapped[date | None] = mapped_column(Date())
    # day, month or year; nullable preserves existing rows whose provider
    # response did not record the original precision.
    first_registration_precision: Mapped[str | None] = mapped_column(String(10))
    first_registration_with_dvla_date: Mapped[date | None] = mapped_column(Date())
    first_registration_with_dvla_precision: Mapped[str | None] = mapped_column(String(10))
    # Sensitive — defaults to Personal visibility even on a Household-scoped
    # vehicle; never included in audit metadata/logs. See class docstring.
    vin: Mapped[str | None] = mapped_column(String(32))
    # Sensitive Data Protection Phase 2B — dual-write only. AES-256-GCM
    # envelopes (mkf1.<key_id>.<payload>, see mykhaya.crypto.field) of the
    # plaintext columns above, bound to this row's id and to the column.
    # Written ONLY through mykhaya.driveway_sensitive, and only when
    # MYKHAYA_DRIVEWAY_FIELD_ENCRYPTION_WRITE is on; nothing reads them yet —
    # registration/vin remain authoritative. Never serialise, log or audit.
    registration_ciphertext: Mapped[str | None] = mapped_column(Text)
    vin_ciphertext: Mapped[str | None] = mapped_column(Text)
    lookup_provider: Mapped[str | None] = mapped_column(String(40))
    lookup_status: Mapped[str | None] = mapped_column(String(30))
    last_successful_lookup: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Ownership: tax_* belongs to the DVLA provider; inspection_* belongs to
    # the MOT provider (DVSA for GB vehicles) and is written ONLY by
    # mykhaya.driveway_mot after a successful refresh — never by a client.
    tax_status: Mapped[str | None] = mapped_column(String(30))
    tax_due_date: Mapped[date | None] = mapped_column(Date())
    # DVLA VES supplementary specifications. These are provider-owned and
    # refreshed only when DVLA returns a non-null value.
    co2_emissions: Mapped[int | None] = mapped_column(Integer)
    euro_status: Mapped[str | None] = mapped_column(String(40))
    type_approval: Mapped[str | None] = mapped_column(String(20))
    wheel_plan: Mapped[str | None] = mapped_column(String(80))
    revenue_weight: Mapped[int | None] = mapped_column(Integer)
    marked_for_export: Mapped[bool | None] = mapped_column(Boolean)
    marked_as_scrapped: Mapped[bool | None] = mapped_column(Boolean)
    date_of_last_v5c_issued: Mapped[date | None] = mapped_column(Date())
    real_driving_emissions: Mapped[str | None] = mapped_column(String(40))
    vehicle_status: Mapped[str | None] = mapped_column(String(40))
    automated_vehicle: Mapped[bool | None] = mapped_column(Boolean)
    art_end_date: Mapped[date | None] = mapped_column(Date())
    # Normalised MOT status: valid | expired | not_yet_due | no_record.
    inspection_status: Mapped[str | None] = mapped_column(String(30))
    # The next MOT date that matters: the current MOT's expiry, or the first
    # MOT due date for a vehicle that has never needed one.
    inspection_due_date: Mapped[date | None] = mapped_column(Date())
    # MOT provider cache state (Driveway MOT Phase 1). Derived provider data:
    # never exported by Home Migration (re-fetched in the target instead).
    mot_first_due_date: Mapped[date | None] = mapped_column(Date())
    mot_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mot_refresh_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # success | not_found | auth_failed | rate_limited | unavailable | malformed
    mot_refresh_outcome: Mapped[str | None] = mapped_column(String(30))
    # The owner's MOT nudge plan (Driveway MOT nudges): {"title", "offsets"
    # (days before expiry), "repeat", "due_date"}. User intent, not provider
    # cache — see mykhaya.driveway_mot_nudges. Null when there is no plan and
    # the single automatic "MOT due" reminder applies instead.
    mot_nudge_plan: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    photo_key: Mapped[str | None] = mapped_column(String(120))
    photo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VehicleMotTest(UuidTimeMixin, Base):
    """One MOT test result for a vehicle, normalised from the MOT provider
    (DVSA for GB). Replaced wholesale on each successful refresh, so a
    repeated refresh never duplicates history. Never stores the registration
    (that is the vehicle's own sensitive field) or a raw provider payload.
    ``group_id`` keeps every query Home-scoped without a join."""

    __tablename__ = "vehicle_mot_tests"
    __table_args__ = (
        Index("ix_vehicle_mot_tests_vehicle_date", "vehicle_id", "test_date"),
        Index(
            "uq_vehicle_mot_tests_provider_number",
            "vehicle_id",
            "provider",
            "test_number",
            unique=True,
            postgresql_where=text("test_number IS NOT NULL"),
        ),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), index=True
    )
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))
    test_number: Mapped[str | None] = mapped_column(String(32))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    test_date: Mapped[date] = mapped_column(Date())
    expiry_date: Mapped[date | None] = mapped_column(Date())
    # passed | failed | other
    result: Mapped[str] = mapped_column(String(20))
    odometer_value: Mapped[int | None] = mapped_column(Integer)
    # mi | km
    odometer_unit: Mapped[str | None] = mapped_column(String(4))
    # read | no_odometer | unreadable | other
    odometer_result: Mapped[str | None] = mapped_column(String(20))
    defects: Mapped[list["VehicleMotDefect"]] = orm_relationship(
        back_populates="test",
        cascade="all, delete-orphan",
        order_by="VehicleMotDefect.position",
    )


class VehicleMotDefect(UuidTimeMixin, Base):
    """A defect/advisory recorded against one MOT test."""

    __tablename__ = "vehicle_mot_defects"
    mot_test_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vehicle_mot_tests.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    # dangerous | major | minor | advisory | prs | fail | user_entered | other
    category: Mapped[str] = mapped_column(String(20))
    dangerous: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    text: Mapped[str] = mapped_column(Text)
    test: Mapped[VehicleMotTest] = orm_relationship(back_populates="defects")
