import asyncio
import json
import secrets
import shutil
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import stripe
import structlog
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from redis.asyncio import Redis
from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from mykhaya import driveway_mot, private_networks
from mykhaya.auth_providers import external_auth_provider_status, external_auth_provider_statuses
from mykhaya.avatars.storage import get_avatar_storage
from mykhaya.billing.client import StripeRequestError, StripeUnavailableError, call_stripe
from mykhaya.billing.config import resolve_stripe_config
from mykhaya.billing.diagnostics import record_billing_diagnostic
from mykhaya.billing.pricing import fetch_price_amount
from mykhaya.billing.reconciliation import (
    NoStripeSubscriptionError,
    ReconciliationValidationError,
    reconcile_home_subscription,
)
from mykhaya.billing.state import SubscriptionOwnershipMismatchError
from mykhaya.billing.webhook_ip_security import (
    STALE_AFTER,
    SYNC_INTERVAL,
    get_security_settings,
    security_stale,
    sync_stripe_webhook_ips,
)
from mykhaya.calendar_highlights import sync_holiday_source
from mykhaya.calendar_provisioning import ensure_personal_calendar
from mykhaya.config import Settings, get_settings
from mykhaya.consumer_mfa_policy import (
    CONSUMER_MFA_POLICY_SETTING_KEY,
    ConsumerMfaPolicyError,
    methods_value,
    policy_value,
    resolve_consumer_mfa_policy,
)
from mykhaya.db import get_db
from mykhaya.driveway_dvla_controls import DvlaBudgetExceeded, DvlaRedisUnavailable
from mykhaya.driveway_mot_provider import (
    MotAuthFailed,
    MotLookupError,
    MotRateLimited,
    MotVehicleNotFound,
)
from mykhaya.driveway_providers import (
    UKDVLAProvider,
    VehicleLookupAuthFailed,
    VehicleLookupNotFound,
    VehicleLookupUnavailable,
)
from mykhaya.entitlements import (
    calendar_usage,
    complimentary_expired_sql_filter,
    effective_plan_sql_filter,
    get_home_subscription,
    member_usage,
    personal_routines_total,
    plan_definition_for,
    record_subscription_event,
    require_within_limit,
    resolve_effective_plan,
    resolve_effective_state,
    revoke_complimentary_access,
)
from mykhaya.external_identities import (
    ExternalIdentityNotFound,
    LastAuthenticationMethodError,
    unlink_anonymised_external_identity,
    unlink_external_identity,
)
from mykhaya.founding_beta_schemas import SignupStateResponse
from mykhaya.home_migration_pcc import (
    MIGRATION_STATUS_COMPLETED,
    MIGRATION_STATUS_DISCARDED,
    MIGRATION_STATUS_FAILED,
    MIGRATION_STATUS_IMPORTING,
    PACKAGE_STORE,
    classify_integrity_error,
    discard_package_file,
    get_package,
    load_package,
    migration_enabled,
    package_checksum,
    package_summary,
    storage_path,
    store_package,
)
from mykhaya.household_permissions import default_profile, home_admin_count, legacy_role
from mykhaya.mailer import resolve_smtp_config, send_email
from mykhaya.managed_demo_homes import ManagedDemoError, ManagedDemoService, fixture_plan
from mykhaya.member_colours import assign_member_colour
from mykhaya.models import (
    ActionToken,
    AdministrativeAuditEvent,
    AdministrativeNote,
    AdminRecoveryCode,
    AdminWebAuthnCredential,
    AuditEvent,
    AuthIdentity,
    BackupRun,
    BetaEnrollment,
    BetaProgramme,
    BillingInterval,
    CalendarEvent,
    CalendarEventLabel,
    CalendarShare,
    ChildProfile,
    ConsumerMfaPolicy,
    ExternalIdentity,
    ExternalIdentityProvider,
    FeatureFlag,
    FeatureKey,
    FeatureOverride,
    Group,
    HomeJoinRequest,
    HomeJoinRequestStatus,
    HomeSubscription,
    HomeSubscriptionEvent,
    HouseholdList,
    HouseholdRelationship,
    HouseholdRoutine,
    IncidentLifecycleState,
    Invitation,
    ManagedDemoHome,
    ManagedDemoType,
    Meal,
    MealPlanEntry,
    Membership,
    MfaEmailChallenge,
    MonitorComponent,
    NativePushDevice,
    NativePushDisabledSource,
    NotificationChannel,
    NotificationDelivery,
    NotificationDeliveryStatus,
    NotificationTemplate,
    NotificationTemplateRevision,
    OperationalHeartbeat,
    OutboxEvent,
    PlatformAdministrator,
    PlatformAdministratorInvitation,
    PlatformHolidayDate,
    PlatformHolidaySource,
    PlatformPushSettings,
    PlatformRole,
    PlatformSession,
    PlatformSessionStatus,
    PlatformSetting,
    PlatformSmtpSettings,
    PlatformStripeSettings,
    ProductUsageEvent,
    PublicIncident,
    PushSubscription,
    Reminder,
    SecurityEvent,
    Session,
    SmtpConnectionSecurity,
    StatusIncidentService,
    StatusIncidentUpdate,
    StripeBillingDiagnostic,
    StripeMode,
    StripeWebhookEvent,
    StripeWebhookFailure,
    StripeWebhookIpSecurityMode,
    StripeWebhookIpSecuritySettings,
    SubscriptionPlan,
    SubscriptionProvider,
    SubscriptionStatus,
    TokenPurpose,
    TrustedDevice,
    User,
    UserMfaMethodRecord,
    UserPasskey,
    Wishlist,
    WorkerJobRecord,
)
from mykhaya.module_registry import (
    ReleaseState,
    feature_modules,
    household_modules,
    module_definition,
)
from mykhaya.monitoring.catalogue import BY_KEY as MONITOR_CATALOGUE
from mykhaya.monitoring.state import effective_state as monitor_effective_state
from mykhaya.notifications.default_templates import (
    DEFAULT_TEMPLATE_VERSION,
    SAMPLE_VARIABLES,
    TEMPLATES,
)
from mykhaya.notifications.engine import enqueue_native_push, notify
from mykhaya.notifications.push import (
    fcm_indicated,
    generate_vapid_keypair,
    resolve_apns_config,
    resolve_push_config,
    send_push,
)
from mykhaya.notifications.templates import (
    MissingRequiredTemplateVariable,
    UnknownTemplateVariable,
    get_override,
    render_notification,
    render_notification_email,
    substitute,
    validate_override_text,
    validate_required_variables,
)
from mykhaya.platform_audit import platform_audit
from mykhaya.platform_health import current_platform_health
from mykhaya.platform_mfa import (
    build_authentication_options,
    build_registration_options,
    claim_totp_step,
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    pop_webauthn_challenge,
    store_webauthn_challenge,
    totp_matched_step,
    totp_provisioning_uri,
    verify_authentication,
    verify_registration,
)
from mykhaya.platform_schemas import (
    AdministratorInvitationAccept,
    AdministratorInvitationCreate,
    AdministratorInvitationPreview,
    AdministratorInvitationResponse,
    AdministratorMfaResetRequest,
    AdministratorSecurityResponse,
    AdministratorSecuritySummaryResponse,
    AdministratorUpdate,
    AnonymiseEligibilityResponse,
    AnonymiseUserRequest,
    BulkLifecycleFailure,
    BulkLifecycleRequest,
    BulkLifecycleResponse,
    ConsumerMfaPolicyResponse,
    ConsumerMfaPolicyUpdate,
    DrivewayDvlaTestRequest,
    DrivewayDvsaTestRequest,
    EntitlementsResponse,
    FeatureFlagUpdate,
    GrantComplimentaryRequest,
    HolidaySourceUpdate,
    HomeAdministratorSummary,
    HomeDeleteEligibilityResponse,
    HomeMigrationHomeRequest,
    HomeMigrationImportRequest,
    HomeMigrationPackageRequest,
    HomeSubscriptionResponse,
    IncidentCreate,
    IncidentDeleteRequest,
    IncidentResolveCreate,
    IncidentUpdateCreate,
    InvitationState,
    ManagedDemoExpiryUpdate,
    ManagedDemoHomeCreate,
    ManagedDemoHomeResponse,
    ManagedDemoPasswordReset,
    ManagedDemoShowcaseReset,
    ManagedDemoTemplateModule,
    ManagedDemoTemplateResponse,
    MfaPolicyResponse,
    MfaPolicyUpdate,
    ModuleUpdate,
    MoveMemberRequest,
    NoteRequest,
    NotificationTemplatePreviewRequest,
    NotificationTemplatePreviewResponse,
    NotificationTemplateResetAllRequest,
    NotificationTemplateResponse,
    NotificationTemplateTestRequest,
    NotificationTemplateTestSendRequest,
    NotificationTemplateUpdate,
    PageResponse,
    PermanentDeleteHomeRequest,
    PlatformActorResponse,
    PlatformLoginRequest,
    PlatformReauthenticateRequest,
    PushGenerateKeysRequest,
    PushTestRequest,
    PushVapidSettingsUpdate,
    RecoveryCodesResponse,
    RecoveryCodeStatusResponse,
    RecoveryCodeVerifyRequest,
    RevokeComplimentaryRequest,
    SensitiveActionRequest,
    SettingUpdate,
    SmtpSettingsUpdate,
    StripeBillingDiagnosticResponse,
    StripeBillingDiagnosticsResponse,
    StripeCheckoutInspectionRequest,
    StripeCheckoutInspectionResponse,
    StripeConfigurationResponse,
    StripeModeSettingsResponse,
    StripePriceInfo,
    StripeSecretClearRequest,
    StripeSettingsUpdate,
    StripeTestConnectionRequest,
    StripeTestConnectionResponse,
    StripeWebhookHealthResponse,
    StripeWebhookIpSecurityResponse,
    StripeWebhookIpSecurityUpdate,
    StripeWebhookSummary,
    SubscriptionDetailResponse,
    SubscriptionEventResponse,
    SubscriptionListItem,
    SubscriptionListResponse,
    SubscriptionSummaryResponse,
    SyslogSettingsUpdate,
    TestEmailRequest,
    TotpCodeRequest,
    TotpDisableRequest,
    TotpSetupResponse,
    WebAuthnAssertionRequest,
    WebAuthnAuthenticationOptionsResponse,
    WebAuthnCredentialRename,
    WebAuthnCredentialResponse,
    WebAuthnRegistrationOptionsResponse,
    WebAuthnRegistrationVerifyRequest,
    WebhookEventSummary,
    WebhookFailureSummary,
)
from mykhaya.platform_security import (
    MFA_POLICY_SETTING_KEY,
    PlatformContext,
    administrator_has_mfa_enrolled,
    clear_admin_cookies,
    enforce_admin_host,
    enforce_admin_network,
    new_admin_session,
    platform_context,
    platform_mfa_flow_context,
    require_recent_auth,
    require_roles,
    resolve_admin_mfa_required,
    set_admin_cookies,
)
from mykhaya.platform_settings import (
    ENVIRONMENT_ONLY_KEYS,
    SETTINGS_SCHEMA,
    resolve_environment_fallback,
    validate_setting_value,
)
from mykhaya.rate_limit import enforce_rate_limit
from mykhaya.routers.features import module_state
from mykhaya.routers.founding_beta import resolve_signup_state
from mykhaya.secrets_crypto import (
    SecretDecryptionError,
    decrypt_secret,
    decrypt_stripe_secret,
    encrypt_secret,
    encrypt_stripe_secret,
)
from mykhaya.security import (
    DUMMY_HASH,
    create_action_token,
    derived_token,
    hash_secret,
    normalise_email,
    password_hash,
    verify_password,
)
from mykhaya.showcase.guards import is_showcase_type
from mykhaya.showcase.registry import modules_for_plan as showcase_modules_for_plan
from mykhaya.status_aggregation import compute_status_snapshot, runner_is_fresh
from mykhaya.syslog_forwarding import (
    SyslogConfig,
    current_dispatcher,
    syslog_config_from_platform_value,
)
from mykhaya.syslog_forwarding import (
    destination_problem as syslog_destination_problem,
)
from mykhaya.themes import clear_user_theme_preferences
from mykhaya.tools.home_migration import (
    LEDGER,
    MAX_FILE_BYTES,
    MigrationError,
    MigrationReplayError,
    export_home,
    import_home,
    inspect_import,
)

router = APIRouter(prefix="/platform", tags=["platform-control-centre"])
log = structlog.get_logger()
ALL_ROLES = tuple(PlatformRole)
OPERATORS = (PlatformRole.owner, PlatformRole.administrator)
SUPPORT = (*OPERATORS, PlatformRole.support)


_MANAGED_DEMO_ACCESS: dict[SubscriptionPlan, Literal["family", "free", "ultimate"]] = {
    SubscriptionPlan.free: "free",
    SubscriptionPlan.family: "family",
    SubscriptionPlan.ultimate: "ultimate",
}

# The PCC "Template" choices, in display order. QA Test remains a supported
# type for existing fixtures but is not offered for new ones.
_MANAGED_DEMO_TEMPLATES: tuple[tuple[ManagedDemoType, str], ...] = (
    (ManagedDemoType.apple_review, "Apple Review"),
    (ManagedDemoType.demo, "Family Demo"),
    (ManagedDemoType.ultimate_demo, "Ultimate Demo"),
    (ManagedDemoType.free_demo, "Free Plan Demo"),
)


async def _reload_context_after_rollback(db: AsyncSession, context: PlatformContext) -> None:
    """A rollback expires every loaded row, including the operator's own
    administrator/session rows the failure audit record is built from."""
    await db.refresh(context.administrator)
    await db.refresh(context.session)


async def _managed_demo_response(
    db: AsyncSession, row: ManagedDemoHome, owner: User
) -> ManagedDemoHomeResponse:
    # Computed from the Home's actual subscription, never assumed — Free
    # Plan Demo and Ultimate Demo resolve to their real plans through the
    # normal entitlement path (see ManagedDemoService.create), so this must
    # reflect the resolved plan rather than hardcoding "family".
    subscription = await get_home_subscription(db, row.home_id)
    access = _MANAGED_DEMO_ACCESS[resolve_effective_plan(subscription)]
    showcase = is_showcase_type(row.fixture_type)
    date_mode: Literal["rolling", "pinned"] | None = (
        "pinned" if row.showcase_date_mode == "pinned" else "rolling" if showcase else None
    )
    return ManagedDemoHomeResponse(
        id=row.id,
        fixture_key=row.fixture_key,
        display_name=row.display_name,
        fixture_type=row.fixture_type.value,
        home_id=row.home_id,
        owner_user_id=row.owner_user_id,
        status=row.status.value,
        template_version=row.template_version,
        expires_at=row.expires_at,
        refreshed_at=row.refreshed_at,
        created_at=row.created_at,
        created_by=row.created_by,
        disabled_at=row.disabled_at,
        account_email=owner.email,
        email_verified=owner.email_verified_at is not None,
        access=access,
        showcase=showcase,
        showcase_populated=row.showcase_populated,
        showcase_date_mode=date_mode,
        showcase_reference_date=row.showcase_reference_date if showcase else None,
        showcase_counts=await ManagedDemoService.showcase_counts(db, row) if showcase else None,
    )


@router.get("/demo-test-homes/templates", response_model=list[ManagedDemoTemplateResponse])
async def managed_demo_templates(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
) -> list[ManagedDemoTemplateResponse]:
    """The create-form catalogue. Showcase modules come from the plan's real
    entitlements via the showcase registry, so the PCC description can never
    promise a module the provisioned plan does not include."""
    result: list[ManagedDemoTemplateResponse] = []
    for fixture_type, label in _MANAGED_DEMO_TEMPLATES:
        plan = fixture_plan(fixture_type)
        showcase = is_showcase_type(fixture_type)
        result.append(
            ManagedDemoTemplateResponse(
                fixture_type=fixture_type.value,
                label=label,
                access=_MANAGED_DEMO_ACCESS[plan],
                showcase=showcase,
                showcase_modules=[
                    ManagedDemoTemplateModule(key=module.key, name=module.name)
                    for module in showcase_modules_for_plan(plan)
                ]
                if showcase
                else [],
            )
        )
    return result


@router.get("/demo-test-homes", response_model=list[ManagedDemoHomeResponse])
async def managed_demo_homes(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[ManagedDemoHomeResponse]:
    rows = (await db.scalars(select(ManagedDemoHome).order_by(ManagedDemoHome.created_at))).all()
    result: list[ManagedDemoHomeResponse] = []
    for row in rows:
        owner = await db.get(User, row.owner_user_id)
        if owner is not None:
            result.append(await _managed_demo_response(db, row, owner))
    return result


@router.post("/demo-test-homes", response_model=ManagedDemoHomeResponse, status_code=201)
async def create_managed_demo_home(
    body: ManagedDemoHomeCreate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> ManagedDemoHomeResponse:
    settings = get_settings()
    require_recent_auth(context, settings)
    fixture_type = ManagedDemoType(body.fixture_type)
    try:
        row = await ManagedDemoService.create(
            db,
            fixture_key=body.fixture_key,
            display_name=body.display_name,
            fixture_type=fixture_type,
            email=str(body.email),
            password=body.password,
            created_by=context.administrator.id,
            expires_at=body.expires_at,
            enabled=body.enabled,
            populate_showcase=body.populate_showcase,
            reference_date=body.showcase_reference_date,
        )
    except ManagedDemoError as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except IntegrityError as exc:
        await db.rollback()
        # Preflight checks and namespaced fixture identities handle normal
        # cases. Keep concurrent genuine conflicts safe for PCC without
        # exposing SQL or database constraint names.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A managed demo/test Home with that fixture key or account email already exists.",
        ) from exc
    except Exception as exc:
        # Provisioning (including showcase seeding) is one transaction: a
        # failure creates nothing, and is audited as such rather than leaving
        # a half-populated Home reported as created.
        await db.rollback()
        log.error(
            "managed_demo_provisioning_failed",
            fixture_type=fixture_type.value,
            error_type=type(exc).__name__,
        )
        await _reload_context_after_rollback(db, context)
        platform_audit(
            db,
            request,
            context,
            "managed_demo.created",
            "managed_demo_home",
            None,
            outcome="failed",
            new={"fixture_key": body.fixture_key, "fixture_type": fixture_type.value},
            failure_category=type(exc).__name__,
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "The Demo/Test Home could not be provisioned. Nothing was created; try again.",
        ) from exc
    audit_new: dict[str, object] = {
        "fixture_key": row.fixture_key,
        "fixture_type": row.fixture_type.value,
    }
    if is_showcase_type(row.fixture_type):
        audit_new["showcase_populated"] = row.showcase_populated
        audit_new["showcase_date_mode"] = row.showcase_date_mode
        audit_new["showcase_reference_date"] = (
            row.showcase_reference_date.isoformat() if row.showcase_reference_date else None
        )
    platform_audit(
        db,
        request,
        context,
        "managed_demo.created",
        "managed_demo_home",
        row.id,
        new=audit_new,
    )
    await db.commit()
    owner = await db.get(User, row.owner_user_id)
    assert owner is not None
    return await _managed_demo_response(db, row, owner)


@router.post("/demo-test-homes/{fixture_id}/enable", response_model=ManagedDemoHomeResponse)
async def enable_managed_demo_home(
    fixture_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> ManagedDemoHomeResponse:
    return await _set_managed_demo_enabled(fixture_id, True, request, context, db)


@router.post("/demo-test-homes/{fixture_id}/disable", response_model=ManagedDemoHomeResponse)
async def disable_managed_demo_home(
    fixture_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> ManagedDemoHomeResponse:
    return await _set_managed_demo_enabled(fixture_id, False, request, context, db)


async def _set_managed_demo_enabled(
    fixture_id: uuid.UUID,
    enabled: bool,
    request: Request,
    context: PlatformContext,
    db: AsyncSession,
) -> ManagedDemoHomeResponse:
    require_recent_auth(context, get_settings())
    row = await db.get(ManagedDemoHome, fixture_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Managed Home not found")
    await ManagedDemoService.set_enabled(db, row, enabled)
    platform_audit(
        db,
        request,
        context,
        f"managed_demo.{'enabled' if enabled else 'disabled'}",
        "managed_demo_home",
        row.id,
    )
    await db.commit()
    owner = await db.get(User, row.owner_user_id)
    assert owner is not None
    return await _managed_demo_response(db, row, owner)


@router.post("/demo-test-homes/{fixture_id}/password", status_code=204)
async def reset_managed_demo_password(
    fixture_id: uuid.UUID,
    body: ManagedDemoPasswordReset,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> None:
    require_recent_auth(context, get_settings())
    row = await db.get(ManagedDemoHome, fixture_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Managed Home not found")
    await ManagedDemoService.reset_password(db, row, body.password)
    platform_audit(db, request, context, "managed_demo.password_reset", "managed_demo_home", row.id)
    await db.commit()


@router.post("/demo-test-homes/{fixture_id}/refresh", response_model=ManagedDemoHomeResponse)
async def refresh_managed_demo_home(
    fixture_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> ManagedDemoHomeResponse:
    require_recent_auth(context, get_settings())
    row = await db.get(ManagedDemoHome, fixture_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Managed Home not found")
    try:
        stale = await ManagedDemoService.refresh_template(db, row)
    except ManagedDemoError as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    platform_audit(
        db,
        request,
        context,
        "managed_demo.refreshed",
        "managed_demo_home",
        row.id,
        reason=body.reason,
    )
    await db.commit()
    if stale is not None:
        await stale.delete_all(get_settings())
    owner = await db.get(User, row.owner_user_id)
    assert owner is not None
    return await _managed_demo_response(db, row, owner)


@router.post("/demo-test-homes/{fixture_id}/showcase-reset", response_model=ManagedDemoHomeResponse)
async def reset_managed_demo_showcase(
    fixture_id: uuid.UUID,
    body: ManagedDemoShowcaseReset,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> ManagedDemoHomeResponse:
    """Restore a Family/Ultimate Demo Home to its curated state.

    Eligibility is enforced here, not in PCC: only a registered showcase
    fixture can be reset, never an ordinary customer Home (which has no
    managed record at all) or another fixture type. Keeps the Home, owner
    account, credentials and Home-level settings; replaces the showcase
    content in one transaction."""
    settings = get_settings()
    require_recent_auth(context, settings)
    row = await db.get(ManagedDemoHome, fixture_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Managed Home not found")
    if not is_showcase_type(row.fixture_type):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only Family Demo and Ultimate Demo Homes have showcase data to reset.",
        )
    previous = {
        "showcase_date_mode": row.showcase_date_mode,
        "showcase_reference_date": (
            row.showcase_reference_date.isoformat() if row.showcase_reference_date else None
        ),
    }
    try:
        stale = await ManagedDemoService.reset_showcase(db, row, reference_date=body.reference_date)
    except ManagedDemoError as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except Exception as exc:
        await db.rollback()
        log.error("managed_demo_showcase_reset_failed", error_type=type(exc).__name__)
        await _reload_context_after_rollback(db, context)
        platform_audit(
            db,
            request,
            context,
            "managed_demo.showcase_reset",
            "managed_demo_home",
            fixture_id,
            outcome="failed",
            reason=body.reason,
            previous=previous,
            failure_category=type(exc).__name__,
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "The showcase data could not be reset. The previous data is unchanged; try again.",
        ) from exc
    platform_audit(
        db,
        request,
        context,
        "managed_demo.showcase_reset",
        "managed_demo_home",
        row.id,
        reason=body.reason,
        previous=previous,
        new={
            "showcase_date_mode": row.showcase_date_mode,
            "showcase_reference_date": (
                row.showcase_reference_date.isoformat() if row.showcase_reference_date else None
            ),
            "showcase_populated": row.showcase_populated,
        },
    )
    await db.commit()
    await stale.delete_all(settings)
    owner = await db.get(User, row.owner_user_id)
    assert owner is not None
    return await _managed_demo_response(db, row, owner)


@router.patch("/demo-test-homes/{fixture_id}/expiry", response_model=ManagedDemoHomeResponse)
async def update_managed_demo_expiry(
    fixture_id: uuid.UUID,
    body: ManagedDemoExpiryUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> ManagedDemoHomeResponse:
    require_recent_auth(context, get_settings())
    row = await db.get(ManagedDemoHome, fixture_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Managed Home not found")
    await ManagedDemoService.set_expiry(db, row, body.expires_at)
    platform_audit(
        db,
        request,
        context,
        "managed_demo.expiry_changed",
        "managed_demo_home",
        row.id,
        new={"expires_at": body.expires_at.isoformat() if body.expires_at else None},
    )
    await db.commit()
    owner = await db.get(User, row.owner_user_id)
    assert owner is not None
    return await _managed_demo_response(db, row, owner)


@router.delete("/demo-test-homes/{fixture_id}", status_code=204)
async def delete_managed_demo_home(
    fixture_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> None:
    require_recent_auth(context, get_settings())
    row = await db.get(ManagedDemoHome, fixture_id)
    if row is None:
        return
    try:
        files = await ManagedDemoService.delete(db, row)
    except ManagedDemoError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    platform_audit(
        db,
        request,
        context,
        "managed_demo.deleted",
        "managed_demo_home",
        fixture_id,
        reason=body.reason,
    )
    await db.commit()
    await files.delete_all(get_settings())


SECURITY = (PlatformRole.owner, PlatformRole.security)
SETTINGS = (PlatformRole.owner,)
# Arbitrary fixed key for the transaction-scoped advisory lock guarding the
# "at least one active Owner" invariant (PCC-SEC-003) — any constant works,
# it just has to be the same constant everywhere it's taken.
OWNER_MEMBERSHIP_LOCK_KEY = 0x4D794B68_4F776E72  # "MyKh" "Ownr" as hex, arbitrary


def actor_response(
    admin: PlatformAdministrator,
    session_status: str,
    *,
    available_factors: list[str] | None = None,
    recovery_codes: list[str] | None = None,
) -> PlatformActorResponse:
    return PlatformActorResponse(
        id=admin.id,
        email=admin.email,
        display_name=admin.display_name,
        role=admin.role,
        mfa_enrolled=admin.mfa_enrolled,
        session_status=session_status,
        available_factors=available_factors or [],
        recovery_codes=recovery_codes,
    )


async def _available_factors(db: AsyncSession, admin: PlatformAdministrator) -> list[str]:
    factors: list[str] = []
    if await db.scalar(
        select(AdminWebAuthnCredential.id).where(
            AdminWebAuthnCredential.administrator_id == admin.id
        )
    ):
        factors.append("passkey")
    if admin.totp_enabled:
        factors.append("totp")
    if await db.scalar(
        select(AdminRecoveryCode.id).where(
            AdminRecoveryCode.administrator_id == admin.id,
            AdminRecoveryCode.used_at.is_(None),
        )
    ):
        factors.append("recovery_code")
    return factors


async def _issue_recovery_codes_if_first_factor(
    db: AsyncSession, settings: Settings, admin: PlatformAdministrator, was_enrolled: bool
) -> list[str] | None:
    """Generates this administrator's recovery codes in the same transaction
    as their *first* completed MFA factor, rather than relying on a second,
    separate frontend call after the fact — a passkey/TOTP registration that
    completes here can never again leave an administrator with a "fully
    enrolled" account and zero recovery codes, even if the browser tab closes
    or the network drops immediately afterwards. Only fires once: an
    administrator adding a second/third factor, or one who already holds
    unused codes, is left untouched (regeneration is still available
    separately via /auth/mfa/recovery-codes)."""
    if was_enrolled:
        return None
    has_codes = await db.scalar(
        select(AdminRecoveryCode.id).where(
            AdminRecoveryCode.administrator_id == admin.id,
            AdminRecoveryCode.used_at.is_(None),
        )
    )
    if has_codes:
        return None
    codes = generate_recovery_codes()
    for code in codes:
        db.add(
            AdminRecoveryCode(
                administrator_id=admin.id, code_hash=hash_recovery_code(settings, code)
            )
        )
    return codes


@router.post("/auth/login", response_model=PlatformActorResponse)
async def login(
    body: PlatformLoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    enforce_admin_host(request, settings)
    source_ip = enforce_admin_network(request, settings)
    await enforce_rate_limit(request, settings, "platform-login", settings.rate_limit_login, 300)
    admin = await db.scalar(
        select(PlatformAdministrator).where(
            PlatformAdministrator.email == normalise_email(str(body.email))
        )
    )
    valid = verify_password(body.password, admin.password_hash if admin else DUMMY_HASH)
    if admin is None or not valid or not admin.is_active:
        db.add(
            SecurityEvent(
                event_type="administrator_login_failed",
                severity="medium",
                outcome="denied",
                administrator_id=admin.id if admin else None,
                source_ip=source_ip,
                request_id=getattr(request.state, "request_id", None),
                safe_detail="Administrator credentials were rejected.",
            )
        )
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "The email or password is not correct.")
    mfa_required = await resolve_admin_mfa_required(db, settings)
    has_mfa = await administrator_has_mfa_enrolled(db, admin.id)
    if has_mfa:
        session_status = PlatformSessionStatus.pending_mfa
    elif mfa_required:
        session_status = PlatformSessionStatus.mfa_setup_required
    else:
        session_status = PlatformSessionStatus.full
    session, raw, csrf = new_admin_session(admin, request, settings, source_ip, session_status)
    db.add(session)
    admin.last_login_at = datetime.now(UTC)
    await db.flush()
    context = PlatformContext(admin, session, source_ip)
    platform_audit(
        db,
        request,
        context,
        "administrator.signed_in",
        "administrator",
        admin.id,
        new={"session_status": session_status.value},
    )
    await db.commit()
    set_admin_cookies(response, raw, csrf, settings)
    factors = (
        await _available_factors(db, admin)
        if session_status == PlatformSessionStatus.pending_mfa
        else []
    )
    return actor_response(admin, session_status.value, available_factors=factors)


@router.get("/auth/me", response_model=PlatformActorResponse)
async def me(
    context: PlatformContext = Depends(platform_mfa_flow_context),
) -> PlatformActorResponse:
    return actor_response(context.administrator, context.session.status.value)


@router.post("/auth/reauthenticate", response_model=PlatformActorResponse)
async def reauthenticate(
    body: PlatformReauthenticateRequest,
    request: Request,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    # PCC-SEC-002: this is a password-guessing surface against an already-valid
    # session cookie (it's what proves "recent auth" for every sensitive
    # action), so it needs the same throttling as every other password/code
    # check — plus a bucket scoped to the specific administrator, since an
    # attacker rotating source IPs would otherwise dodge the IP-only bucket
    # while still hammering one identity. Mirrors the two-bucket pattern
    # already used for Managed Child sign-in (mykhaya.routers.auth).
    await enforce_rate_limit(request, settings, "platform-reauth", 8, 300)
    identity_bucket = "platform-reauth-identity:" + hash_secret(
        str(context.administrator.id), settings.secret_key.get_secret_value()
    )
    await enforce_rate_limit(request, settings, identity_bucket, 8, 300)
    if not verify_password(body.password, context.administrator.password_hash):
        db.add(
            SecurityEvent(
                event_type="administrator_reauthentication_failed",
                severity="medium",
                outcome="denied",
                administrator_id=context.administrator.id,
                source_ip=context.source_ip,
                request_id=getattr(request.state, "request_id", None),
                safe_detail="Re-authentication password was rejected.",
            )
        )
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "The password is not correct.")
    context.session.authenticated_at = datetime.now(UTC)
    platform_audit(
        db,
        request,
        context,
        "administrator.reauthenticated",
        "administrator",
        context.administrator.id,
    )
    await db.commit()
    return actor_response(context.administrator, context.session.status.value)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
) -> None:
    context.session.revoked_at = datetime.now(UTC)
    platform_audit(db, request, context, "administrator.signed_out", "session", context.session.id)
    await db.commit()
    clear_admin_cookies(response)


@router.get("/auth/sessions")
async def list_sessions(
    context: PlatformContext = Depends(platform_context), db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = (
        await db.scalars(
            select(PlatformSession)
            .where(
                PlatformSession.administrator_id == context.administrator.id,
                PlatformSession.revoked_at.is_(None),
                PlatformSession.absolute_expires_at > datetime.now(UTC),
            )
            .order_by(PlatformSession.last_seen_at.desc())
            .limit(50)
        )
    ).all()
    return [
        {
            "id": row.id,
            "created_at": row.created_at,
            "last_seen_at": row.last_seen_at,
            "absolute_expires_at": row.absolute_expires_at,
            "user_agent": row.user_agent,
            "source_ip": row.source_ip,
            "current": row.id == context.session.id,
        }
        for row in rows
    ]


@router.delete("/auth/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_own_session(
    session_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    """Revoke a single one of your own sessions (e.g. an old device you no
    longer use) without signing out everywhere — the complement to
    /auth/revoke-all. Scoped to the caller's own administrator_id, same as
    list_sessions, so this can never be used to revoke someone else's
    session."""
    require_recent_auth(context, settings)
    row = await db.scalar(
        select(PlatformSession).where(
            PlatformSession.id == session_id,
            PlatformSession.administrator_id == context.administrator.id,
            PlatformSession.revoked_at.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That session could not be found.")
    row.revoked_at = datetime.now(UTC)
    platform_audit(db, request, context, "administrator.session_revoked", "session", row.id)
    await db.commit()


@router.post("/auth/revoke-all", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_all_admin_sessions(
    body: SensitiveActionRequest,
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    require_recent_auth(context, settings)
    await db.execute(
        update(PlatformSession)
        .where(
            PlatformSession.administrator_id == context.administrator.id,
            PlatformSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    platform_audit(
        db,
        request,
        context,
        "administrator.sessions_revoked",
        "administrator",
        context.administrator.id,
        reason=body.reason,
    )
    await db.commit()
    clear_admin_cookies(response)


def _ensure_session_status(context: PlatformContext, *allowed: PlatformSessionStatus) -> None:
    if context.session.status not in allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This action is not available right now.")


async def _complete_login_step(
    db: AsyncSession,
    request: Request,
    response: Response,
    context: PlatformContext,
    settings: Settings,
    action: str,
) -> PlatformContext:
    """Shared tail for every 'this proves the second factor' endpoint.

    If the session was still mid-flow (pending_mfa or mfa_setup_required),
    proving the second factor is a genuine privilege boundary — a
    password-verified principal is not the same as a fully authenticated one —
    so this issues a *new* session with a new token and revokes the old one,
    rather than flipping a status flag on the same token in place. That closes
    the session-fixation gap a boolean-only transition would leave open: the
    pre-MFA token never itself becomes a fully privileged token, whether it was
    proving an existing factor or completing first-time mandatory enrollment.

    If the session was already full (an already-authenticated administrator
    voluntarily enrolling an *additional* method from their Security page),
    there is no privilege transition to protect, so the existing session is
    left untouched.
    """
    if context.session.status == PlatformSessionStatus.full:
        platform_audit(db, request, context, action, "administrator", context.administrator.id)
        await db.commit()
        return context

    context.session.revoked_at = datetime.now(UTC)
    new_session, raw, csrf = new_admin_session(
        context.administrator, request, settings, context.source_ip, PlatformSessionStatus.full
    )
    db.add(new_session)
    await db.flush()
    new_context = PlatformContext(context.administrator, new_session, context.source_ip)
    platform_audit(
        db,
        request,
        new_context,
        action,
        "administrator",
        context.administrator.id,
        new={"session_rotated": True},
    )
    await db.commit()
    set_admin_cookies(response, raw, csrf, settings)
    return new_context


@router.post("/auth/mfa/totp/setup", response_model=TotpSetupResponse)
async def setup_totp(
    request: Request,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TotpSetupResponse:
    """Generates and stores a new (not-yet-active) secret — mykhaya.platform_mfa
    encrypts it the same way the SMTP/VAPID secrets are encrypted at rest.
    totp_enabled stays False until /totp/verify proves the administrator can
    actually generate a valid code with it."""
    _ensure_session_status(
        context, PlatformSessionStatus.full, PlatformSessionStatus.mfa_setup_required
    )
    await enforce_rate_limit(request, settings, "platform-mfa-setup", 10, 300)
    secret = generate_totp_secret()
    context.administrator.totp_secret_encrypted = encrypt_secret(settings, secret)
    context.administrator.totp_enabled = False
    context.administrator.totp_verified_at = None
    await db.commit()
    return TotpSetupResponse(
        secret=secret,
        provisioning_uri=totp_provisioning_uri(secret, context.administrator.email),
    )


@router.post("/auth/mfa/totp/verify", response_model=PlatformActorResponse)
async def verify_totp_setup(
    body: TotpCodeRequest,
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    _ensure_session_status(
        context, PlatformSessionStatus.full, PlatformSessionStatus.mfa_setup_required
    )
    await enforce_rate_limit(request, settings, "platform-mfa-setup", 10, 300)
    admin = context.administrator
    if not admin.totp_secret_encrypted:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start TOTP setup before verifying a code.")
    try:
        secret = decrypt_secret(settings, admin.totp_secret_encrypted)
    except SecretDecryptionError as cause:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start TOTP setup again.") from cause
    step = totp_matched_step(secret, body.code)
    if step is None or not await claim_totp_step(settings, "totp-setup", admin.id, step):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not correct.")
    was_enrolled = await administrator_has_mfa_enrolled(db, admin.id)
    admin.totp_enabled = True
    admin.totp_verified_at = datetime.now(UTC)
    admin.mfa_enrolled = True
    recovery_codes = await _issue_recovery_codes_if_first_factor(db, settings, admin, was_enrolled)
    new_context = await _complete_login_step(
        db,
        request,
        response,
        context,
        settings,
        "administrator.mfa_enrolled" if not was_enrolled else "administrator.totp_enabled",
    )
    if recovery_codes is not None:
        platform_audit(
            db,
            request,
            new_context,
            "administrator.recovery_codes_generated",
            "administrator",
            admin.id,
        )
        await db.commit()
    return actor_response(admin, new_context.session.status.value, recovery_codes=recovery_codes)


@router.post("/auth/mfa/totp/disable", status_code=status.HTTP_204_NO_CONTENT)
async def disable_totp(
    body: TotpDisableRequest,
    request: Request,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    require_recent_auth(context, settings)
    admin = context.administrator
    if not admin.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "TOTP is not enabled.")
    has_webauthn = (
        await db.scalar(
            select(AdminWebAuthnCredential.id).where(
                AdminWebAuthnCredential.administrator_id == admin.id
            )
        )
    ) is not None
    if not has_webauthn and await resolve_admin_mfa_required(db, settings):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This is your only second factor and MFA is required. Add another method "
            "before removing this one.",
        )
    admin.totp_enabled = False
    admin.totp_secret_encrypted = None
    admin.totp_verified_at = None
    admin.mfa_enrolled = has_webauthn
    platform_audit(
        db,
        request,
        context,
        "administrator.totp_disabled",
        "administrator",
        admin.id,
        reason=body.reason,
    )
    await db.commit()


@router.post("/auth/mfa/totp/login-verify", response_model=PlatformActorResponse)
async def verify_totp_login(
    body: TotpCodeRequest,
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    _ensure_session_status(context, PlatformSessionStatus.pending_mfa)
    await enforce_rate_limit(request, settings, "platform-mfa-verify", 8, 300)
    admin = context.administrator
    if not admin.totp_enabled or not admin.totp_secret_encrypted:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not correct.")
    try:
        secret = decrypt_secret(settings, admin.totp_secret_encrypted)
    except SecretDecryptionError as cause:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not correct.") from cause
    step = totp_matched_step(secret, body.code)
    if step is None or not await claim_totp_step(settings, "totp-login", admin.id, step):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not correct.")
    await _complete_login_step(
        db, request, response, context, settings, "administrator.mfa_verified"
    )
    return actor_response(admin, "full")


@router.post(
    "/auth/mfa/webauthn/register/options", response_model=WebAuthnRegistrationOptionsResponse
)
async def webauthn_register_options(
    request: Request,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WebAuthnRegistrationOptionsResponse:
    _ensure_session_status(
        context, PlatformSessionStatus.full, PlatformSessionStatus.mfa_setup_required
    )
    await enforce_rate_limit(request, settings, "platform-mfa-setup", 10, 300)
    existing = list(
        await db.scalars(
            select(AdminWebAuthnCredential.credential_id).where(
                AdminWebAuthnCredential.administrator_id == context.administrator.id
            )
        )
    )
    options_json, challenge = build_registration_options(
        settings,
        context.administrator.id,
        context.administrator.email,
        context.administrator.display_name,
        existing,
    )
    await store_webauthn_challenge(settings, "register", context.session.id, challenge)
    return WebAuthnRegistrationOptionsResponse(options_json=options_json)


@router.post("/auth/mfa/webauthn/register/verify", response_model=PlatformActorResponse)
async def webauthn_register_verify(
    body: WebAuthnRegistrationVerifyRequest,
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    _ensure_session_status(
        context, PlatformSessionStatus.full, PlatformSessionStatus.mfa_setup_required
    )
    await enforce_rate_limit(request, settings, "platform-mfa-setup", 10, 300)
    challenge = await pop_webauthn_challenge(settings, "register", context.session.id)
    if challenge is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This registration attempt has expired.")
    result = verify_registration(settings, body.credential_json, challenge)
    if result is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This passkey could not be registered.")
    admin = context.administrator
    was_enrolled = await administrator_has_mfa_enrolled(db, admin.id)
    db.add(
        AdminWebAuthnCredential(
            administrator_id=admin.id,
            credential_id=result.credential_id,
            public_key=result.public_key,
            sign_count=result.sign_count,
            label=body.label,
        )
    )
    admin.mfa_enrolled = True
    recovery_codes = await _issue_recovery_codes_if_first_factor(db, settings, admin, was_enrolled)
    new_context = await _complete_login_step(
        db,
        request,
        response,
        context,
        settings,
        "administrator.mfa_enrolled" if not was_enrolled else "administrator.passkey_registered",
    )
    if recovery_codes is not None:
        platform_audit(
            db,
            request,
            new_context,
            "administrator.recovery_codes_generated",
            "administrator",
            admin.id,
        )
        await db.commit()
    return actor_response(admin, new_context.session.status.value, recovery_codes=recovery_codes)


@router.get("/auth/mfa/webauthn/credentials", response_model=list[WebAuthnCredentialResponse])
async def list_webauthn_credentials(
    context: PlatformContext = Depends(platform_context), db: AsyncSession = Depends(get_db)
) -> list[WebAuthnCredentialResponse]:
    rows = list(
        await db.scalars(
            select(AdminWebAuthnCredential)
            .where(AdminWebAuthnCredential.administrator_id == context.administrator.id)
            .order_by(AdminWebAuthnCredential.created_at)
        )
    )
    return [
        WebAuthnCredentialResponse(
            id=row.id, label=row.label, created_at=row.created_at, last_used_at=row.last_used_at
        )
        for row in rows
    ]


@router.patch(
    "/auth/mfa/webauthn/credentials/{credential_id}", response_model=WebAuthnCredentialResponse
)
async def rename_webauthn_credential(
    credential_id: uuid.UUID,
    body: WebAuthnCredentialRename,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
) -> WebAuthnCredentialResponse:
    row = await db.scalar(
        select(AdminWebAuthnCredential).where(
            AdminWebAuthnCredential.id == credential_id,
            AdminWebAuthnCredential.administrator_id == context.administrator.id,
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That passkey could not be found.")
    row.label = body.label
    await db.commit()
    return WebAuthnCredentialResponse(
        id=row.id, label=row.label, created_at=row.created_at, last_used_at=row.last_used_at
    )


@router.delete(
    "/auth/mfa/webauthn/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_webauthn_credential(
    credential_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    require_recent_auth(context, settings)
    admin = context.administrator
    row = await db.scalar(
        select(AdminWebAuthnCredential).where(
            AdminWebAuthnCredential.id == credential_id,
            AdminWebAuthnCredential.administrator_id == admin.id,
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That passkey could not be found.")
    remaining = await db.scalar(
        select(func.count())
        .select_from(AdminWebAuthnCredential)
        .where(
            AdminWebAuthnCredential.administrator_id == admin.id,
            AdminWebAuthnCredential.id != credential_id,
        )
    )
    if not remaining and not admin.totp_enabled and await resolve_admin_mfa_required(db, settings):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This is your only second factor and MFA is required. Add another method "
            "before removing this one.",
        )
    await db.delete(row)
    admin.mfa_enrolled = bool(remaining) or admin.totp_enabled
    platform_audit(db, request, context, "administrator.passkey_removed", "administrator", admin.id)
    await db.commit()


@router.post(
    "/auth/mfa/webauthn/login/options", response_model=WebAuthnAuthenticationOptionsResponse
)
async def webauthn_login_options(
    request: Request,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> WebAuthnAuthenticationOptionsResponse:
    _ensure_session_status(context, PlatformSessionStatus.pending_mfa)
    await enforce_rate_limit(request, settings, "platform-mfa-verify", 8, 300)
    credential_ids = list(
        await db.scalars(
            select(AdminWebAuthnCredential.credential_id).where(
                AdminWebAuthnCredential.administrator_id == context.administrator.id
            )
        )
    )
    if not credential_ids:
        raise HTTPException(status.HTTP_409_CONFLICT, "No passkey is registered.")
    options_json, challenge = build_authentication_options(settings, credential_ids)
    await store_webauthn_challenge(settings, "login", context.session.id, challenge)
    return WebAuthnAuthenticationOptionsResponse(options_json=options_json)


@router.post("/auth/mfa/webauthn/login/verify", response_model=PlatformActorResponse)
async def webauthn_login_verify(
    body: WebAuthnAssertionRequest,
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    _ensure_session_status(context, PlatformSessionStatus.pending_mfa)
    await enforce_rate_limit(request, settings, "platform-mfa-verify", 8, 300)
    challenge = await pop_webauthn_challenge(settings, "login", context.session.id)
    if challenge is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This sign-in attempt has expired.")
    try:
        parsed = json.loads(body.credential_json)
        raw_id = parsed["rawId"] if "rawId" in parsed else parsed["id"]
    except (json.JSONDecodeError, KeyError, TypeError) as cause:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "That passkey is not recognised."
        ) from cause
    credential_id = bytes_to_base64url(base64url_to_bytes(raw_id))
    row = await db.scalar(
        select(AdminWebAuthnCredential).where(
            AdminWebAuthnCredential.administrator_id == context.administrator.id,
            AdminWebAuthnCredential.credential_id == credential_id,
        )
    )
    if row is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That passkey is not recognised.")
    new_sign_count = verify_authentication(
        settings, body.credential_json, challenge, row.public_key, row.sign_count
    )
    if new_sign_count is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That passkey could not be verified.")
    row.sign_count = new_sign_count
    row.last_used_at = datetime.now(UTC)
    await _complete_login_step(
        db, request, response, context, settings, "administrator.mfa_verified"
    )
    return actor_response(context.administrator, "full")


@router.post("/auth/mfa/recovery-codes", response_model=RecoveryCodesResponse)
async def generate_recovery_codes_endpoint(
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(platform_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RecoveryCodesResponse:
    """Regenerating invalidates every previous code — there is only ever one
    active batch per administrator, matching 'regeneration invalidates all
    previous recovery codes.'"""
    require_recent_auth(context, settings)
    admin = context.administrator
    # The authoritative check, not the cached admin.mfa_enrolled flag — recovery
    # codes are only meaningful as a backup for a real, currently-enrolled
    # factor.
    if not await administrator_has_mfa_enrolled(db, admin.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Set up a passkey or authenticator app before generating recovery codes.",
        )
    await db.execute(
        delete(AdminRecoveryCode).where(AdminRecoveryCode.administrator_id == admin.id)
    )
    codes = generate_recovery_codes()
    for code in codes:
        db.add(
            AdminRecoveryCode(
                administrator_id=admin.id, code_hash=hash_recovery_code(settings, code)
            )
        )
    platform_audit(
        db,
        request,
        context,
        "administrator.recovery_codes_generated",
        "administrator",
        admin.id,
        reason=body.reason,
    )
    await db.commit()
    return RecoveryCodesResponse(codes=codes)


@router.get("/auth/mfa/recovery-codes/status", response_model=RecoveryCodeStatusResponse)
async def recovery_code_status(
    context: PlatformContext = Depends(platform_context), db: AsyncSession = Depends(get_db)
) -> RecoveryCodeStatusResponse:
    remaining = await db.scalar(
        select(func.count())
        .select_from(AdminRecoveryCode)
        .where(
            AdminRecoveryCode.administrator_id == context.administrator.id,
            AdminRecoveryCode.used_at.is_(None),
        )
    )
    return RecoveryCodeStatusResponse(remaining=remaining or 0)


@router.post("/auth/mfa/recovery-codes/login-verify", response_model=PlatformActorResponse)
async def verify_recovery_code_login(
    body: RecoveryCodeVerifyRequest,
    request: Request,
    response: Response,
    context: PlatformContext = Depends(platform_mfa_flow_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    _ensure_session_status(context, PlatformSessionStatus.pending_mfa)
    await enforce_rate_limit(request, settings, "platform-mfa-verify", 8, 300)
    code_hash = hash_recovery_code(settings, body.code)
    # PCC-SEC-004: a plain SELECT-then-mutate here would let two concurrent
    # requests both read the code as unused before either commits, consuming
    # it twice. A single conditional UPDATE...WHERE used_at IS NULL is
    # atomic — PostgreSQL row-locks the matched row for the duration of the
    # UPDATE, so a second concurrent UPDATE against the same row blocks until
    # the first commits, then re-evaluates the WHERE clause and finds
    # used_at is no longer NULL. Only one request can ever get a matched row
    # back, regardless of worker/process/replica concurrency.
    consumed = await db.execute(
        update(AdminRecoveryCode)
        .where(
            AdminRecoveryCode.administrator_id == context.administrator.id,
            AdminRecoveryCode.code_hash == code_hash,
            AdminRecoveryCode.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
        .returning(AdminRecoveryCode.id)
    )
    if consumed.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That recovery code is not valid.")
    platform_audit(
        db,
        request,
        context,
        "administrator.recovery_code_used",
        "administrator",
        context.administrator.id,
    )
    await _complete_login_step(
        db, request, response, context, settings, "administrator.mfa_verified"
    )
    return actor_response(context.administrator, "full")


@router.get("/auth/mfa/policy", response_model=MfaPolicyResponse)
async def mfa_policy(
    _: PlatformContext = Depends(require_roles(*OPERATORS, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MfaPolicyResponse:
    return MfaPolicyResponse(
        required=await resolve_admin_mfa_required(db, settings),
        environment_enforced=settings.admin_mfa_required,
    )


@router.put("/auth/mfa/policy", response_model=MfaPolicyResponse)
async def update_mfa_policy(
    body: MfaPolicyUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MfaPolicyResponse:
    require_recent_auth(context, settings)
    if settings.admin_mfa_required:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "MFA is required by this deployment's environment configuration and cannot be "
            "turned off here.",
        )
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == MFA_POLICY_SETTING_KEY)
    )
    previous = bool(row.value.get("required")) if row else False
    if row is None:
        row = PlatformSetting(key=MFA_POLICY_SETTING_KEY, value={"required": body.required})
        db.add(row)
    else:
        row.value = {"required": body.required}
    row.updated_by = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "platform.mfa_policy_changed",
        "platform_setting",
        None,
        reason=body.reason,
        previous={"required": previous},
        new={"required": body.required},
    )
    await db.commit()
    return MfaPolicyResponse(required=body.required, environment_enforced=False)


def _consumer_policy_response(
    *, configured: str, effective: str, source: str, methods: set[str], settings: Settings
) -> ConsumerMfaPolicyResponse:
    return ConsumerMfaPolicyResponse(
        configured=configured,
        effective=effective,
        source=source,
        allowed_methods=sorted(methods),
        enforcement_enabled=settings.browser_mfa_handoff_enabled,
    )


async def _consumer_platform_values(db: AsyncSession) -> tuple[str, set[str]]:
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == CONSUMER_MFA_POLICY_SETTING_KEY)
    )
    value = row.value if row else {}
    return str(value.get("policy", "optional")), set(
        value.get("allowed_methods", ["totp", "email"])
    )


async def _validate_consumer_policy_users(
    db: AsyncSession, settings: Settings, user_ids: list[uuid.UUID]
) -> None:
    """Validate effective policies after a pending policy change is flushed."""
    for user_id in user_ids:
        try:
            await resolve_consumer_mfa_policy(db, user_id, settings)
        except ConsumerMfaPolicyError:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This policy would leave some users without an available MFA method.",
            ) from None


@router.get("/auth/mfa/browser-policy", response_model=ConsumerMfaPolicyResponse)
async def consumer_mfa_platform_policy(
    _: PlatformContext = Depends(require_roles(*OPERATORS, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsumerMfaPolicyResponse:
    configured, methods = await _consumer_platform_values(db)
    return _consumer_policy_response(
        configured=configured,
        effective=configured,
        source="platform",
        methods=methods,
        settings=settings,
    )


@router.put("/auth/mfa/browser-policy", response_model=ConsumerMfaPolicyResponse)
async def update_consumer_mfa_platform_policy(
    body: ConsumerMfaPolicyUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsumerMfaPolicyResponse:
    require_recent_auth(context, settings)
    configured = policy_value(body.policy)
    if configured == "inherit":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Platform policy cannot inherit.")
    methods = methods_value(body.allowed_methods)
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == CONSUMER_MFA_POLICY_SETTING_KEY)
    )
    previous = row.value if row else {"policy": "optional", "allowed_methods": ["totp", "email"]}
    if row is None:
        row = PlatformSetting(key=CONSUMER_MFA_POLICY_SETTING_KEY, value={})
        db.add(row)
    row.value = {"policy": configured, "allowed_methods": methods}
    row.updated_by = context.administrator.id
    await db.flush()
    user_ids = list(await db.scalars(select(User.id).where(User.is_active.is_(True))))
    try:
        await _validate_consumer_policy_users(db, settings, user_ids)
    except HTTPException:
        await db.rollback()
        raise
    platform_audit(
        db,
        request,
        context,
        "MFA_PLATFORM_POLICY_CHANGED",
        "platform_setting",
        None,
        reason=body.reason,
        previous=previous,
        new=row.value,
    )
    if configured == "required":
        platform_audit(db, request, context, "MFA_ENFORCEMENT_ENABLED", "platform_setting", None)
    elif previous.get("policy") == "required":
        platform_audit(db, request, context, "MFA_ENFORCEMENT_DISABLED", "platform_setting", None)
    await db.commit()
    return _consumer_policy_response(
        configured=configured,
        effective=configured,
        source="platform",
        methods=set(methods),
        settings=settings,
    )


@router.get("/homes/{group_id}/auth/mfa-policy", response_model=ConsumerMfaPolicyResponse)
async def consumer_mfa_home_policy(
    group_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*OPERATORS, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsumerMfaPolicyResponse:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    platform_policy, methods = await _consumer_platform_values(db)
    configured = group.mfa_policy.value
    effective = (
        "required" if configured == "required" or platform_policy == "required" else "optional"
    )
    source = "home" if configured == "required" else "platform"
    if group.mfa_allowed_methods is not None:
        methods &= set(group.mfa_allowed_methods)
    return _consumer_policy_response(
        configured=configured,
        effective=effective,
        source=source,
        methods=methods,
        settings=settings,
    )


@router.put("/homes/{group_id}/auth/mfa-policy", response_model=ConsumerMfaPolicyResponse)
async def update_consumer_mfa_home_policy(
    group_id: uuid.UUID,
    body: ConsumerMfaPolicyUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsumerMfaPolicyResponse:
    require_recent_auth(context, settings)
    group = await db.get(Group, group_id, with_for_update=True)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    configured = policy_value(body.policy)
    methods = methods_value(body.allowed_methods)
    platform_policy, platform_methods = await _consumer_platform_values(db)
    if configured == "optional" and platform_policy == "required":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A Home cannot weaken the platform MFA requirement."
        )
    if not (set(methods) & platform_methods):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The Home must retain a method allowed by the platform."
        )
    previous = {"policy": group.mfa_policy.value, "allowed_methods": group.mfa_allowed_methods}
    group.mfa_policy = ConsumerMfaPolicy(configured)
    group.mfa_allowed_methods = None if set(methods) == platform_methods else methods
    await db.flush()
    member_ids = list(
        await db.scalars(
            select(Membership.user_id).where(
                Membership.group_id == group.id,
                Membership.removed_at.is_(None),
            )
        )
    )
    try:
        await _validate_consumer_policy_users(db, settings, member_ids)
    except HTTPException:
        await db.rollback()
        raise
    platform_audit(
        db,
        request,
        context,
        "MFA_HOME_POLICY_CHANGED",
        "home",
        group.id,
        reason=body.reason,
        previous=previous,
        new={"policy": configured, "allowed_methods": group.mfa_allowed_methods},
    )
    await db.commit()
    effective = (
        "required" if configured == "required" or platform_policy == "required" else "optional"
    )
    return _consumer_policy_response(
        configured=configured,
        effective=effective,
        source="home" if configured == "required" else "platform",
        methods=set(methods) & platform_methods,
        settings=settings,
    )


@router.get("/users/{user_id}/auth/mfa-policy", response_model=ConsumerMfaPolicyResponse)
async def consumer_mfa_user_policy(
    user_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsumerMfaPolicyResponse:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    policy = await resolve_consumer_mfa_policy(db, user_id, settings)
    return _consumer_policy_response(
        configured=user.mfa_policy.value,
        effective=policy.effective,
        source=policy.source,
        methods=set(policy.allowed_methods),
        settings=settings,
    )


@router.put("/users/{user_id}/auth/mfa-policy", response_model=ConsumerMfaPolicyResponse)
async def update_consumer_mfa_user_policy(
    user_id: uuid.UUID,
    body: ConsumerMfaPolicyUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsumerMfaPolicyResponse:
    require_recent_auth(context, settings)
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    configured = policy_value(body.policy)
    methods = methods_value(body.allowed_methods)
    current = await resolve_consumer_mfa_policy(db, user_id, settings)
    if configured == "optional" and current.required and current.source != "user":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A User cannot weaken an inherited MFA requirement."
        )
    _, platform_methods = await _consumer_platform_values(db)
    if not (set(methods) & platform_methods):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The User must retain a method allowed by the platform."
        )
    previous = {"policy": user.mfa_policy.value, "allowed_methods": user.mfa_allowed_methods}
    user.mfa_policy = ConsumerMfaPolicy(configured)
    user.mfa_allowed_methods = methods
    await db.flush()
    try:
        await _validate_consumer_policy_users(db, settings, [user.id])
    except HTTPException:
        await db.rollback()
        raise
    event = (
        "MFA_USER_FORCED"
        if configured == "required"
        else "MFA_USER_FORCE_REMOVED"
        if previous["policy"] == "required"
        else "MFA_USER_POLICY_CHANGED"
    )
    platform_audit(
        db,
        request,
        context,
        event,
        "user",
        user.id,
        reason=body.reason,
        previous=previous,
        new={"policy": configured, "allowed_methods": methods},
    )
    await db.commit()
    resolved = await resolve_consumer_mfa_policy(db, user_id, settings)
    return _consumer_policy_response(
        configured=configured,
        effective=resolved.effective,
        source=resolved.source,
        methods=set(resolved.allowed_methods),
        settings=settings,
    )


@router.get("/administrators/{administrator_id}/security")
async def administrator_security(
    administrator_id: uuid.UUID,
    context: PlatformContext = Depends(require_roles(*OPERATORS, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
) -> AdministratorSecurityResponse | AdministratorSecuritySummaryResponse:
    """PCC-SEC-006: visibility is split from authority-to-modify. Owner sees
    the full detail (including raw session IPs/user-agents) for anyone,
    including other Owners — Owner already has that authority everywhere
    else. Administrator/Security get a reduced summary (no raw session IPs,
    user agents, session IDs, or per-credential labels) and, mirroring the
    MFA-reset fix, no visibility into an Owner target at all — being able to
    *inspect* an Owner's security posture is itself privileged information
    those roles don't need, independent of the fact they can't *act* on it.

    This is deliberately narrower than what Security can see via
    security_events/audit_events (NEW-001, accepted by design — see those
    functions' docstrings): a security-monitoring role legitimately needs
    "which IP touched this event" platform-wide, but not "here is this
    Owner's full session/credential inventory," which is what this endpoint
    guards.

    Viewing your own security page always gets the full shape regardless of
    role — this is the same endpoint the Security tab uses to list your own
    passkey/session IDs so you can rename/remove/revoke them, which needs the
    real data, not a summary, and there is no visibility concern in showing
    your own account its own detail."""
    admin = await db.get(PlatformAdministrator, administrator_id)
    if admin is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That administrator could not be found.")
    is_self = administrator_id == context.administrator.id
    is_owner_caller = context.administrator.role == PlatformRole.owner or is_self
    if admin.role == PlatformRole.owner and not is_owner_caller:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only a Platform Owner can view another Owner's security detail.",
        )
    remaining = await db.scalar(
        select(func.count())
        .select_from(AdminRecoveryCode)
        .where(AdminRecoveryCode.administrator_id == admin.id, AdminRecoveryCode.used_at.is_(None))
    )
    active_sessions = (
        await db.scalars(
            select(PlatformSession)
            .where(
                PlatformSession.administrator_id == admin.id,
                PlatformSession.revoked_at.is_(None),
                PlatformSession.absolute_expires_at > datetime.now(UTC),
            )
            .order_by(PlatformSession.last_seen_at.desc())
            .limit(50)
        )
    ).all()
    if not is_owner_caller:
        return AdministratorSecuritySummaryResponse(
            id=admin.id,
            email=admin.email,
            display_name=admin.display_name,
            role=admin.role,
            is_active=admin.is_active,
            mfa_enrolled=admin.mfa_enrolled,
            totp_enabled=admin.totp_enabled,
            totp_verified_at=admin.totp_verified_at,
            webauthn_credential_count=await db.scalar(
                select(func.count())
                .select_from(AdminWebAuthnCredential)
                .where(AdminWebAuthnCredential.administrator_id == admin.id)
            )
            or 0,
            recovery_codes_remaining=remaining or 0,
            active_session_count=len(active_sessions),
            last_seen_at=active_sessions[0].last_seen_at if active_sessions else None,
        )
    credentials = list(
        await db.scalars(
            select(AdminWebAuthnCredential)
            .where(AdminWebAuthnCredential.administrator_id == admin.id)
            .order_by(AdminWebAuthnCredential.created_at)
        )
    )
    return AdministratorSecurityResponse(
        id=admin.id,
        email=admin.email,
        display_name=admin.display_name,
        role=admin.role,
        is_active=admin.is_active,
        mfa_enrolled=admin.mfa_enrolled,
        totp_enabled=admin.totp_enabled,
        totp_verified_at=admin.totp_verified_at,
        webauthn_credentials=[
            WebAuthnCredentialResponse(
                id=row.id, label=row.label, created_at=row.created_at, last_used_at=row.last_used_at
            )
            for row in credentials
        ],
        recovery_codes_remaining=remaining or 0,
        sessions=[
            {
                "id": row.id,
                "created_at": row.created_at,
                "last_seen_at": row.last_seen_at,
                "absolute_expires_at": row.absolute_expires_at,
                "user_agent": row.user_agent,
                "source_ip": row.source_ip,
            }
            for row in active_sessions
        ],
    )


@router.patch("/administrators/{administrator_id}", response_model=PlatformActorResponse)
async def update_administrator(
    administrator_id: uuid.UUID,
    body: AdministratorUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    require_recent_auth(context, settings)
    # PCC-SEC-003: the final-Owner check below reads a COUNT over rows other
    # than the one this transaction locks with with_for_update() — under plain
    # READ COMMITTED that count is not protected by that row lock, so two
    # concurrent requests each demoting a *different* one of the last two
    # Owners could each see "at least one other Owner" and both commit,
    # leaving zero. A transaction-scoped advisory lock serializes every call
    # to this endpoint globally (released automatically at commit/rollback),
    # which is enough here since Owner-affecting mutations are a rare,
    # low-throughput administrative action, not a hot path.
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": OWNER_MEMBERSHIP_LOCK_KEY})
    admin = await db.scalar(
        select(PlatformAdministrator)
        .where(PlatformAdministrator.id == administrator_id)
        .with_for_update()
    )
    if admin is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That administrator could not be found.")
    next_active = admin.is_active if body.is_active is None else body.is_active
    next_role = admin.role if body.role is None else body.role
    if (not next_active or next_role != PlatformRole.owner) and admin.role == PlatformRole.owner:
        other_owners = await db.scalar(
            select(func.count())
            .select_from(PlatformAdministrator)
            .where(
                PlatformAdministrator.role == PlatformRole.owner,
                PlatformAdministrator.is_active.is_(True),
                PlatformAdministrator.id != admin.id,
            )
        )
        if not other_owners:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This is the final active Platform Owner. Promote another administrator to "
                "Owner before changing this one.",
            )
    previous = {"is_active": admin.is_active, "role": admin.role.value}
    admin.is_active = next_active
    admin.role = next_role
    if not next_active:
        await db.execute(
            update(PlatformSession)
            .where(
                PlatformSession.administrator_id == admin.id,
                PlatformSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
    platform_audit(
        db,
        request,
        context,
        "administrator.updated",
        "administrator",
        admin.id,
        reason=body.reason,
        previous=previous,
        new={"is_active": next_active, "role": next_role.value},
    )
    await db.commit()
    return actor_response(admin, "full")


@router.post("/administrators/{administrator_id}/mfa/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_administrator_mfa(
    administrator_id: uuid.UUID,
    body: AdministratorMfaResetRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    """Clears every second factor for another administrator — e.g. they lost
    their device. They will be sent through MFA enrollment again on their next
    login if the policy still requires it; this never leaves them permanently
    locked out, but it does force re-enrollment rather than silently trusting
    the old (possibly compromised) device again."""
    require_recent_auth(context, settings)
    if administrator_id == context.administrator.id:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Use your own Security page to manage your own MFA methods.",
        )
    admin = await db.get(PlatformAdministrator, administrator_id)
    if admin is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That administrator could not be found.")
    # PCC-SEC-001: require_roles above lets both Owner and Security reach this
    # endpoint (Security legitimately needs to be able to respond to a lost
    # device without waiting on an Owner), but Security must never be able to
    # touch an Owner's MFA — that would let a lower-privileged role strip the
    # highest-privilege account's second factor and force it out of every
    # session. Only an Owner may target an Owner.
    if admin.role == PlatformRole.owner and context.administrator.role != PlatformRole.owner:
        db.add(
            SecurityEvent(
                event_type="administrator_mfa_reset_denied_role_escalation",
                severity="high",
                outcome="denied",
                administrator_id=context.administrator.id,
                source_ip=context.source_ip,
                request_id=getattr(request.state, "request_id", None),
                safe_detail=(
                    f"A {context.administrator.role.value} attempted to reset a Platform "
                    "Owner's MFA and was denied."
                ),
            )
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only a Platform Owner can reset another Owner's MFA.",
        )
    admin.totp_enabled = False
    admin.totp_secret_encrypted = None
    admin.totp_verified_at = None
    admin.mfa_enrolled = False
    await db.execute(
        delete(AdminWebAuthnCredential).where(AdminWebAuthnCredential.administrator_id == admin.id)
    )
    await db.execute(
        delete(AdminRecoveryCode).where(AdminRecoveryCode.administrator_id == admin.id)
    )
    await db.execute(
        update(PlatformSession)
        .where(PlatformSession.administrator_id == admin.id, PlatformSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    platform_audit(
        db,
        request,
        context,
        "administrator.mfa_reset",
        "administrator",
        admin.id,
        reason=body.reason,
    )
    await db.commit()


def _invitation_state(row: PlatformAdministratorInvitation) -> InvitationState:
    if row.revoked_at is not None:
        return "revoked"
    if row.accepted_at is not None:
        return "accepted"
    if row.expires_at <= datetime.now(UTC):
        return "expired"
    return "pending"


async def _invitation_response(
    db: AsyncSession, row: PlatformAdministratorInvitation
) -> AdministratorInvitationResponse:
    inviter = await db.get(PlatformAdministrator, row.invited_by) if row.invited_by else None
    return AdministratorInvitationResponse(
        id=row.id,
        email=row.email,
        display_name=row.display_name,
        role=row.role,
        state=_invitation_state(row),
        invited_by_display_name=inviter.display_name if inviter else None,
        created_at=row.created_at,
        expires_at=row.expires_at,
        accepted_at=row.accepted_at,
        revoked_at=row.revoked_at,
    )


INVITATION_EXPIRY = timedelta(hours=24)


async def _send_invitation_email(
    db: AsyncSession,
    settings: Settings,
    row: PlatformAdministratorInvitation,
    inviter_display_name: str,
    raw_token: str,
) -> None:
    subject, message, html = await render_notification_email(
        db,
        settings,
        "platform_administrator_invitation",
        {
            "inviter_display_name": inviter_display_name,
            "role": row.role.value.replace("_", " ").title(),
            "link": f"{settings.admin_url}/accept-invitation?token={raw_token}",
            "expires_at": row.expires_at.isoformat(),
        },
    )
    await notify(
        db,
        settings=settings,
        recipient_email=row.email,
        notification_type="platform_administrator_invitation",
        title=subject,
        body=message,
        idempotency_key=f"platform_administrator_invitation:{row.id}:{row.token_hash}",
        html_body=html,
    )


@router.post(
    "/administrators/invitations",
    response_model=AdministratorInvitationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_administrator_invitation(
    body: AdministratorInvitationCreate,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AdministratorInvitationResponse:
    """The only normal path to a new PlatformAdministrator besides the
    one-time bootstrap script — see docs/architecture/administrative-authentication.md.
    Owner-only, fresh-auth-gated, since this can grant platform-wide access
    (including, if role=owner, another Owner)."""
    require_recent_auth(context, settings)
    email = normalise_email(body.email)
    existing_admin = await db.scalar(
        select(PlatformAdministrator.id).where(PlatformAdministrator.email == email)
    )
    if existing_admin is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An administrator with that email already exists."
        )
    active_invitation = await db.scalar(
        select(PlatformAdministratorInvitation.id).where(
            PlatformAdministratorInvitation.email == email,
            PlatformAdministratorInvitation.accepted_at.is_(None),
            PlatformAdministratorInvitation.revoked_at.is_(None),
            PlatformAdministratorInvitation.expires_at > datetime.now(UTC),
        )
    )
    if active_invitation is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An active invitation already exists for that address."
        )
    raw_token = secrets.token_urlsafe(32)
    row = PlatformAdministratorInvitation(
        email=email,
        display_name=body.display_name.strip(),
        role=body.role,
        token_hash=hash_secret(raw_token, settings.secret_key.get_secret_value()),
        invited_by=context.administrator.id,
        expires_at=datetime.now(UTC) + INVITATION_EXPIRY,
    )
    db.add(row)
    await db.flush()
    await _send_invitation_email(db, settings, row, context.administrator.display_name, raw_token)
    platform_audit(
        db,
        request,
        context,
        "platform_administrator_invitation.created",
        "platform_administrator_invitation",
        row.id,
        reason=body.reason,
        new={"email": row.email, "role": row.role.value},
    )
    await db.commit()
    return await _invitation_response(db, row)


@router.get("/administrators/invitations", response_model=list[AdministratorInvitationResponse])
async def list_administrator_invitations(
    _: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
) -> list[AdministratorInvitationResponse]:
    rows = (
        await db.scalars(
            select(PlatformAdministratorInvitation)
            .order_by(PlatformAdministratorInvitation.created_at.desc())
            .limit(200)
        )
    ).all()
    return [await _invitation_response(db, row) for row in rows]


@router.post(
    "/administrators/invitations/{invitation_id}/resend",
    response_model=AdministratorInvitationResponse,
)
async def resend_administrator_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AdministratorInvitationResponse:
    """Reissuing generates a genuinely new random token and overwrites
    token_hash on the same row — the previous raw link, wherever it ended up,
    no longer matches anything and is rejected the same way an unknown token
    would be."""
    require_recent_auth(context, settings)
    row = await db.scalar(
        select(PlatformAdministratorInvitation)
        .where(PlatformAdministratorInvitation.id == invitation_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That invitation could not be found.")
    if row.accepted_at is not None or row.revoked_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This invitation is no longer active.")
    raw_token = secrets.token_urlsafe(32)
    row.token_hash = hash_secret(raw_token, settings.secret_key.get_secret_value())
    row.expires_at = datetime.now(UTC) + INVITATION_EXPIRY
    await _send_invitation_email(db, settings, row, context.administrator.display_name, raw_token)
    platform_audit(
        db,
        request,
        context,
        "platform_administrator_invitation.reissued",
        "platform_administrator_invitation",
        row.id,
    )
    await db.commit()
    return await _invitation_response(db, row)


@router.post(
    "/administrators/invitations/{invitation_id}/revoke",
    response_model=AdministratorInvitationResponse,
)
async def revoke_administrator_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AdministratorInvitationResponse:
    require_recent_auth(context, settings)
    row = await db.scalar(
        select(PlatformAdministratorInvitation)
        .where(PlatformAdministratorInvitation.id == invitation_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That invitation could not be found.")
    if row.accepted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Accepted invitations cannot be revoked.")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        platform_audit(
            db,
            request,
            context,
            "platform_administrator_invitation.revoked",
            "platform_administrator_invitation",
            row.id,
        )
        await db.commit()
    return await _invitation_response(db, row)


@router.get("/administrators/invitations/preview", response_model=AdministratorInvitationPreview)
async def preview_administrator_invitation(
    request: Request,
    token: str = Query(min_length=30, max_length=500),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AdministratorInvitationPreview:
    """No session exists yet at this point — gated by host/network like every
    admin-subdomain route, plus a rate limit, but not by platform_context."""
    enforce_admin_host(request, settings)
    enforce_admin_network(request, settings)
    await enforce_rate_limit(request, settings, "platform-admin-invitation", 20, 300)
    digest = hash_secret(token, settings.secret_key.get_secret_value())
    row = await db.scalar(
        select(PlatformAdministratorInvitation).where(
            PlatformAdministratorInvitation.token_hash == digest
        )
    )
    if row is None or _invitation_state(row) != "pending":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This invitation is invalid or has expired."
        )
    inviter = await db.get(PlatformAdministrator, row.invited_by) if row.invited_by else None
    return AdministratorInvitationPreview(
        email=row.email,
        display_name=row.display_name,
        role=row.role,
        invited_by_display_name=inviter.display_name if inviter else None,
        expires_at=row.expires_at,
    )


@router.post("/administrators/invitations/accept", response_model=PlatformActorResponse)
async def accept_administrator_invitation(
    body: AdministratorInvitationAccept,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlatformActorResponse:
    """Establishes the invited person's own password and creates their
    PlatformAdministrator row — the only place besides the bootstrap script
    that does so. From here the brand-new account goes through exactly the
    same session-issuance and MFA-policy logic as an ordinary /auth/login:
    mfa_setup_required if policy demands it (this administrator has no MFA
    yet, by construction), otherwise full."""
    enforce_admin_host(request, settings)
    source_ip = enforce_admin_network(request, settings)
    await enforce_rate_limit(request, settings, "platform-admin-invitation", 20, 300)
    digest = hash_secret(body.token, settings.secret_key.get_secret_value())
    row = await db.scalar(
        select(PlatformAdministratorInvitation)
        .where(PlatformAdministratorInvitation.token_hash == digest)
        .with_for_update()
    )
    if row is None or _invitation_state(row) != "pending":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This invitation is invalid or has expired."
        )
    existing_admin = await db.scalar(
        select(PlatformAdministrator.id).where(PlatformAdministrator.email == row.email)
    )
    if existing_admin is not None:
        # Someone else already claimed this email between preview and accept.
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An administrator with that email already exists."
        )
    admin = PlatformAdministrator(
        email=row.email,
        display_name=row.display_name,
        password_hash=password_hash.hash(body.password),
        role=row.role,
        mfa_enrolled=False,
    )
    db.add(admin)
    try:
        await db.flush()
    except IntegrityError as cause:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "An administrator with that email already exists."
        ) from cause
    row.accepted_at = datetime.now(UTC)

    mfa_required = await resolve_admin_mfa_required(db, settings)
    session_status = (
        PlatformSessionStatus.mfa_setup_required if mfa_required else PlatformSessionStatus.full
    )
    session, raw, csrf = new_admin_session(admin, request, settings, source_ip, session_status)
    db.add(session)
    await db.flush()
    context = PlatformContext(admin, session, source_ip)
    platform_audit(
        db,
        request,
        context,
        "platform_administrator_invitation.accepted",
        "platform_administrator_invitation",
        row.id,
    )
    platform_audit(
        db,
        request,
        context,
        "administrator.created",
        "administrator",
        admin.id,
        new={"role": admin.role.value, "invited_via": "invitation"},
    )
    await db.commit()
    set_admin_cookies(response, raw, csrf, settings)
    return actor_response(admin, session_status.value)


@router.get("/overview")
async def overview(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    last_day = now - timedelta(hours=24)
    user_counts = (
        await db.execute(
            select(
                func.count(User.id),
                func.count(User.id).filter(User.email_verified_at.is_not(None)),
                func.count(User.id).filter(User.email_verified_at.is_(None)),
                func.count(User.id).filter(User.is_active.is_(True)),
                func.count(User.id).filter(User.is_active.is_(False)),
            )
        )
    ).one()
    group_counts = (
        await db.execute(
            select(
                func.count(Group.id),
                func.count(Group.id).filter(Group.is_active.is_(True)),
                func.count(Group.id).filter(Group.is_active.is_(False)),
            )
        )
    ).one()
    failed_logins = (
        await db.scalar(
            select(func.count(SecurityEvent.id)).where(
                SecurityEvent.event_type.in_(["login_failed", "administrator_login_failed"]),
                SecurityEvent.created_at >= last_day,
            )
        )
        or 0
    )
    locked_accounts = (
        await db.scalar(
            select(func.count(AuthIdentity.user_id)).where(AuthIdentity.locked_until > now)
        )
        or 0
    )
    active_sessions = (
        await db.scalar(
            select(func.count(Session.id)).where(
                Session.revoked_at.is_(None), Session.expires_at > now
            )
        )
        or 0
    )
    active_admin_sessions = (
        await db.scalar(
            select(func.count(PlatformSession.id)).where(
                PlatformSession.revoked_at.is_(None),
                PlatformSession.idle_expires_at > now,
                PlatformSession.absolute_expires_at > now,
            )
        )
        or 0
    )
    admin_counts = (
        await db.execute(
            select(
                func.count(PlatformAdministrator.id).filter(
                    PlatformAdministrator.is_active.is_(True)
                ),
                func.count(PlatformAdministrator.id).filter(
                    PlatformAdministrator.is_active.is_(True),
                    PlatformAdministrator.mfa_enrolled.is_(True),
                ),
            )
        )
    ).one()
    current_health = await current_platform_health(db, settings, now=now)
    failed_jobs = current_health.actionable_failed_jobs
    queue_depth: int | None = current_health.queue_depth

    heartbeats = {
        row.service: row for row in (await db.scalars(select(OperationalHeartbeat))).all()
    }
    service_states: list[dict[str, str]] = [{"service": "Database", "state": "Healthy"}]
    actions: list[dict[str, str]] = []
    for service in ("worker", "scheduler"):
        heartbeat = heartbeats.get(service)
        stale = heartbeat is None or (now - heartbeat.observed_at).total_seconds() > 30
        state = "Unavailable" if heartbeat is None else ("Degraded" if stale else "Healthy")
        service_states.append({"service": service.title(), "state": state})
        if stale:
            actions.append(
                {
                    "severity": "critical" if heartbeat is None else "warning",
                    "title": f"{service.title()} heartbeat is missing or stale",
                    "detail": f"Check the {service} service process.",
                    "href": "/health",
                }
            )
    service_states.append(
        {
            "service": "Queue",
            "state": current_health.queue_state.title(),
        }
    )
    if current_health.queue_reason:
        actions.append(
            {
                "severity": "warning",
                "title": "Queue has unprocessed work",
                "detail": current_health.queue_reason,
                "href": "/jobs",
            }
        )
    email_configured = current_health.smtp.configured
    service_states.append(
        {"service": "Email", "state": "Healthy" if email_configured else "Not configured"}
    )
    if failed_jobs:
        actions.append(
            {
                "severity": "warning",
                "title": f"{failed_jobs} background job{'s' if failed_jobs != 1 else ''} failed",
                "detail": "Inspect the safe failure details and retry eligible jobs.",
                "href": "/jobs",
            }
        )
    if not email_configured:
        actions.append(
            {
                "severity": "warning",
                "title": "Email is not configured",
                "detail": "Configure a transport before enabling email-dependent journeys.",
                "href": "/mail",
            }
        )
    stripe_webhook = current_health.stripe_webhook
    if stripe_webhook.configured:
        service_states.append({"service": "Stripe webhooks", "state": stripe_webhook.state.title()})
        if stripe_webhook.reason:
            actions.append(
                {
                    "severity": "warning",
                    "title": "Stripe webhook processing is degraded",
                    "detail": stripe_webhook.reason,
                    "href": "/subscriptions",
                }
            )

    metadata_candidates = {
        "version": settings.version,
        "channel": settings.build_channel,
    }
    if settings.environment != "production":
        metadata_candidates.update(
            {
                "commit": settings.commit_sha,
                "build_time": settings.build_time,
                "environment": settings.environment,
            }
        )
    valid_metadata = {
        key: value
        for key, value in metadata_candidates.items()
        if isinstance(value, str) and value.strip() and value.casefold() != "unknown"
    }
    if settings.environment == "production" and "version" not in valid_metadata:
        actions.append(
            {
                "severity": "warning",
                "title": "Deployment version metadata is missing",
                "detail": "Populate the release build arguments in the deployment workflow.",
                "href": "/health",
            }
        )

    admin_activity = (
        await db.scalars(
            select(AdministrativeAuditEvent)
            .where(AdministrativeAuditEvent.outcome == "succeeded")
            .order_by(AdministrativeAuditEvent.created_at.desc())
            .limit(8)
        )
    ).all()
    household_activity = (
        await db.scalars(
            select(AuditEvent)
            .where(AuditEvent.action.in_(["user.registered", "group.created"]))
            .order_by(AuditEvent.created_at.desc())
            .limit(8)
        )
    ).all()
    failed_job_activity = (
        await db.scalars(
            select(WorkerJobRecord)
            .where(WorkerJobRecord.status == "failed")
            .order_by(WorkerJobRecord.finished_at.desc())
            .limit(5)
        )
    ).all()
    recent_activity_rows: list[dict[str, Any]] = [
        {
            "id": str(row.id),
            "action": row.action,
            "target_type": row.target_type,
            "created_at": row.created_at,
        }
        for row in admin_activity
    ]
    recent_activity_rows.extend(
        [
            {
                "id": str(row.id),
                "action": row.action,
                "target_type": row.target_type,
                "created_at": row.created_at,
            }
            for row in household_activity
        ]
    )
    recent_activity_rows.extend(
        [
            {
                "id": str(row.id),
                "action": "email.delivery_failed"
                if row.topic == "notification.email"
                else "job.failed",
                "target_type": "job",
                "created_at": row.finished_at or row.created_at,
            }
            for row in failed_job_activity
        ]
    )
    recent_activity = sorted(
        recent_activity_rows,
        key=lambda item: item["created_at"],
        reverse=True,
    )[:8]

    overall = "Healthy"
    if any(item["state"] in {"Unavailable", "Degraded"} for item in service_states):
        overall = "Degraded"
    elif actions:
        overall = "Warning"
    return {
        "users": dict(
            zip(
                ("total", "verified", "unverified", "active", "suspended"), user_counts, strict=True
            )
        ),
        "homes": dict(zip(("total", "active", "suspended"), group_counts, strict=True)),
        "metrics": {
            "users": user_counts[0],
            "homes": group_counts[0],
            "active_sessions": active_sessions,
            "failed_jobs": failed_jobs,
        },
        "security": {
            "failed_logins_24h": failed_logins,
            "locked_accounts": locked_accounts,
            "active_administrator_sessions": active_admin_sessions,
            "administrators_with_mfa": admin_counts[1],
            "active_administrators": admin_counts[0],
        },
        "operations": {"queue_depth": queue_depth},
        "status": {"state": overall, "checked_at": now},
        "health": service_states,
        "actions": actions,
        "recent_activity": recent_activity,
        "deployment": valid_metadata,
    }


LifecycleState = Literal["active", "disabled", "archived", "all"]


def _lifecycle_state(is_active: bool, archived_at: datetime | None) -> str:
    if archived_at is not None:
        return "archived"
    return "active" if is_active else "disabled"


def _beta_subscription_summary(
    subscription: HomeSubscription | None,
) -> tuple[str | None, str]:
    if subscription is None:
        return None, "free"
    return subscription.complimentary_source, resolve_effective_plan(subscription).value


def _user_presentation_lifecycle(user: User) -> str:
    """PCC display only (Slice 5B §20) — never used for filtering/
    notification-eligibility, which stay exactly Active/Disabled/Archived
    via _lifecycle_state (an anonymised user is, operationally, still just
    Archived: is_active=False, archived_at set). This exists solely so the
    User detail/list responses can render "Anonymised" instead of
    "Archived" once anonymised_at is set, per the explicit instruction not
    to invent a fourth operational lifecycle state anywhere else."""
    if user.anonymised_at is not None:
        return "anonymised"
    return _lifecycle_state(user.is_active, user.archived_at)


def _lifecycle_filter(
    model: type[User] | type[Group], lifecycle: LifecycleState | None
) -> Any | None:
    """Shared Active/Disabled/Archived/All filter for the PCC users/homes
    list endpoints (migration 0053_lifecycle_archived_state). Deliberately a
    new, explicit `lifecycle` param rather than changing what the existing
    `active` bool param means — `active=false` still matches every non-Active
    row exactly as it always has, now including Archived ones too, which
    were never a distinct row shape before this migration."""
    if lifecycle is None or lifecycle == "all":
        return None
    if lifecycle == "archived":
        return model.archived_at.is_not(None)
    if lifecycle == "active":
        return and_(model.is_active.is_(True), model.archived_at.is_(None))
    return and_(model.is_active.is_(False), model.archived_at.is_(None))  # disabled


class LifecycleActionError(Exception):
    """A per-target lifecycle transition that can't be applied — expected,
    recoverable, and safe to surface verbatim (never wraps an unexpected
    exception). Raised by the _apply_*_disable/archive/restore helpers below
    and caught by both the single-entity endpoints (→ HTTPException) and the
    Slice 4 bulk endpoints (→ one entry in the response's `failed` list),
    so both call sites reject the same transitions for the same reasons."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


async def _apply_user_disable(db: AsyncSession, user: User) -> str:
    """Mutates `user` toward Disabled and revokes its Sessions/TrustedDevices
    — the single source of truth for user suspend_user (single-entity) and
    bulk_user_lifecycle (Slice 4) share. Returns the previous lifecycle
    label for the caller's audit event. Does not write audit or commit —
    callers differ on batching, so they own that."""
    if user.archived_at is not None:
        raise LifecycleActionError("archived", "This user is archived. Restore the user instead.")
    previous_lifecycle = _lifecycle_state(user.is_active, user.archived_at)
    now = datetime.now(UTC)
    user.is_active = False
    user.suspended_at = now
    await db.execute(
        update(Session)
        .where(Session.user_id == user.id, Session.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.execute(
        update(TrustedDevice)
        .where(TrustedDevice.user_id == user.id, TrustedDevice.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return previous_lifecycle


async def _apply_user_archive(db: AsyncSession, user: User) -> str:
    """Shared by archive_user (single-entity) and bulk_user_lifecycle. Always
    a safe idempotent success on an already-archived user, matching
    archive_user's existing behaviour."""
    previous_lifecycle = _lifecycle_state(user.is_active, user.archived_at)
    now = datetime.now(UTC)
    user.is_active = False
    user.suspended_at = now
    user.archived_at = now
    await db.execute(
        update(Session)
        .where(Session.user_id == user.id, Session.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.execute(
        update(TrustedDevice)
        .where(TrustedDevice.user_id == user.id, TrustedDevice.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return previous_lifecycle


def _apply_home_disable(group: Group) -> str:
    """Shared by home_state's suspend action and bulk_home_lifecycle."""
    if group.archived_at is not None:
        raise LifecycleActionError("archived", "This Home is archived. Restore the Home instead.")
    previous_lifecycle = _lifecycle_state(group.is_active, group.archived_at)
    group.is_active = False
    group.suspended_at = datetime.now(UTC)
    return previous_lifecycle


def _apply_home_archive(group: Group) -> str:
    """Shared by home_state's archive action and bulk_home_lifecycle. Only
    the Home's own row changes — member User accounts are never touched."""
    previous_lifecycle = _lifecycle_state(group.is_active, group.archived_at)
    now = datetime.now(UTC)
    group.is_active = False
    group.suspended_at = now
    group.archived_at = now
    return previous_lifecycle


@router.get("/users", response_model=PageResponse)
async def users(
    q: str | None = Query(default=None, max_length=100),
    verified: bool | None = None,
    active: bool | None = None,
    lifecycle: LifecycleState | None = Query(default=None),
    sort: Literal[
        "created_at", "email", "display_name", "last_login_at", "last_activity_at"
    ] = "created_at",
    direction: Literal["asc", "desc"] = "desc",
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> PageResponse:
    filters: list[Any] = []
    if q:
        term = f"%{q.strip()}%"
        filters.append(or_(User.email.ilike(term), User.display_name.ilike(term)))
    if verified is not None:
        filters.append(
            User.email_verified_at.is_not(None) if verified else User.email_verified_at.is_(None)
        )
    lifecycle_filter = _lifecycle_filter(User, lifecycle)
    if lifecycle_filter is not None:
        filters.append(lifecycle_filter)
    elif active is not None:
        filters.append(User.is_active.is_(active))
    where = and_(*filters)
    total = await db.scalar(select(func.count(User.id)).where(where)) or 0
    column = getattr(User, sort)
    order = column.asc() if direction == "asc" else column.desc()
    rows = (
        await db.scalars(
            select(User)
            .where(where)
            .order_by(order, User.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    ids = [row.id for row in rows]
    home_counts: dict[uuid.UUID, int] = (
        {
            user_id: count
            for user_id, count in (
                await db.execute(
                    select(Membership.user_id, func.count(Membership.id))
                    .where(Membership.user_id.in_(ids), Membership.removed_at.is_(None))
                    .group_by(Membership.user_id)
                )
            ).all()
        }
        if ids
        else {}
    )
    session_counts: dict[uuid.UUID, int] = (
        {
            user_id: count
            for user_id, count in (
                await db.execute(
                    select(Session.user_id, func.count(Session.id))
                    .where(
                        Session.user_id.in_(ids),
                        Session.revoked_at.is_(None),
                        Session.expires_at > datetime.now(UTC),
                    )
                    .group_by(Session.user_id)
                )
            ).all()
        }
        if ids
        else {}
    )
    return PageResponse(
        items=[
            {
                "id": row.id,
                "email": row.email,
                "display_name": row.display_name,
                "verified": row.email_verified_at is not None,
                "active": row.is_active,
                "lifecycle": _user_presentation_lifecycle(row),
                "created_at": row.created_at,
                "last_login_at": row.last_login_at,
                "last_activity_at": row.last_activity_at,
                "home_count": home_counts.get(row.id, 0),
                "session_count": session_counts.get(row.id, 0),
            }
            for row in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/users/{user_id}")
async def user_detail(
    user_id: uuid.UUID,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    memberships = (
        await db.execute(
            select(Membership, Group)
            .join(Group, Group.id == Membership.group_id)
            .where(Membership.user_id == user_id, Membership.removed_at.is_(None))
            .limit(100)
        )
    ).all()
    sessions = (
        await db.scalars(
            select(Session)
            .where(Session.user_id == user_id, Session.revoked_at.is_(None))
            .order_by(Session.last_seen_at.desc())
            .limit(50)
        )
    ).all()
    notes = (
        await db.scalars(
            select(AdministrativeNote)
            .where(
                AdministrativeNote.target_type == "user", AdministrativeNote.target_id == user_id
            )
            .order_by(AdministrativeNote.created_at.desc())
            .limit(50)
        )
    ).all()
    consumer_policy = await resolve_consumer_mfa_policy(db, user_id, settings)
    password_available = await db.scalar(
        select(AuthIdentity.id).where(AuthIdentity.user_id == user_id)
    )
    mfa_methods = (
        await db.execute(
            select(UserMfaMethodRecord.method, UserMfaMethodRecord.enabled).where(
                UserMfaMethodRecord.user_id == user_id
            )
        )
    ).all()
    beta_participation = (
        await db.execute(
            select(
                BetaProgramme.slug,
                BetaEnrollment.home_id,
                BetaEnrollment.terms_version,
                BetaEnrollment.joined_at,
                BetaEnrollment.status,
                BetaEnrollment.status_changed_at,
                BetaEnrollment.status_reason,
                BetaEnrollment.capacity_exempt,
            )
            .join(BetaEnrollment, BetaEnrollment.programme_id == BetaProgramme.id)
            .where(BetaEnrollment.joined_user_id == user_id)
        )
    ).all()
    beta_home_ids = [row[1] for row in beta_participation]
    beta_subscriptions = (
        {
            row.group_id: row
            for row in await db.scalars(
                select(HomeSubscription).where(HomeSubscription.group_id.in_(beta_home_ids))
            )
        }
        if beta_home_ids
        else {}
    )
    founding_beta = []
    for row in beta_participation:
        subscription = beta_subscriptions.get(row[1])
        entitlement_source, effective_plan = _beta_subscription_summary(subscription)
        founding_beta.append(
            {
                "programme": row[0],
                "home_id": row[1],
                "terms_version": row[2],
                "joined_at": row[3],
                "status": row[4].value,
                "status_changed_at": row[5],
                "status_reason": row[6],
                "capacity_exempt": row[7],
                "entitlement_source": entitlement_source,
                "effective_plan": effective_plan,
            }
        )
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        # The person's own Country or region preference, read-only here
        # (Owner-approved limited PCC visibility, §21.17). Code only; the
        # PCC shows the name from the canonical dataset.
        "country_code": user.country_code,
        "verified": user.email_verified_at is not None,
        "active": user.is_active,
        "lifecycle": _user_presentation_lifecycle(user),
        "anonymised_at": user.anonymised_at,
        "password_available": password_available is not None,
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
        "last_activity_at": user.last_activity_at,
        "homes": [
            {"id": group.id, "name": group.name, "role": membership.role}
            for membership, group in memberships
        ],
        "founding_beta_participant": bool(beta_participation),
        "founding_beta": founding_beta,
        "sessions": [
            {
                "id": row.id,
                "created_at": row.created_at,
                "last_seen_at": row.last_seen_at,
                "expires_at": row.expires_at,
                "user_agent": row.user_agent,
            }
            for row in sessions
        ],
        "notes": [
            {
                "id": row.id,
                "body": row.body,
                "created_at": row.created_at,
                "administrator_id": row.administrator_id,
            }
            for row in notes
        ],
        "authentication_mfa": {
            "configured": user.mfa_policy,
            "effective": consumer_policy.effective,
            "source": consumer_policy.source,
            "allowed_methods": sorted(consumer_policy.allowed_methods),
            "methods": [
                {"method": method.value, "enabled": enabled} for method, enabled in mfa_methods
            ],
        },
        # What the signed-in administrator may do here, derived from the same
        # role tuples the mutation routes enforce. The UI only hides controls
        # with this; every route still enforces its own role server-side.
        "viewer_permissions": _user_viewer_permissions(context),
    }


def _user_viewer_permissions(context: PlatformContext) -> dict[str, bool]:
    role = context.administrator.role
    return {
        "change_mfa_policy": role in OPERATORS,
        "disconnect_sign_in_methods": role in OPERATORS,
        "cleanup_anonymised_sign_in_methods": role
        in (PlatformRole.owner, PlatformRole.administrator, PlatformRole.security),
        "manage_founding_beta_places": role in OPERATORS,
        "revoke_sessions": role in SUPPORT,
    }


# Consumer audit actions (written by mykhaya.audit for the user's own
# authentication ceremonies) shown in the PCC Authentication tab. Only fixed,
# operator-safe labels are returned; audit metadata is never exposed. The
# generic external_identity.* actions are omitted because the provider routes
# also write the provider-specific actions below for the same event.
_USER_AUTH_EVENT_LABELS: dict[str, tuple[str, str]] = {
    "session.created": ("Signed in", "success"),
    "MFA_LOGIN_SUCCEEDED": ("Two-factor verification completed", "success"),
    "MFA_LOGIN_FAILED": ("Two-factor verification failed", "failure"),
    "APPLE_LOGIN_SUCCESS": ("Signed in with Apple", "success"),
    "APPLE_LOGIN_FAILED": ("Apple sign-in failed", "failure"),
    "GOOGLE_LOGIN_SUCCESS": ("Signed in with Google", "success"),
    "APPLE_IDENTITY_REGISTERED": ("Registered with Apple", "info"),
    "GOOGLE_IDENTITY_REGISTERED": ("Registered with Google", "info"),
    "APPLE_IDENTITY_LINKED": ("Apple connected", "info"),
    "GOOGLE_IDENTITY_LINKED": ("Google connected", "info"),
    "APPLE_IDENTITY_UNLINKED": ("Apple disconnected by the user", "info"),
    "GOOGLE_IDENTITY_UNLINKED": ("Google disconnected by the user", "info"),
    "session.revoked": ("Signed out of a session", "info"),
    "trusted_device.others_revoked": ("Signed out of other devices", "info"),
    "password.reset": ("Password reset", "info"),
    "password.setup": ("Password set up", "info"),
    "MFA_TOTP_ENROLLED": ("Authenticator app enrolled", "info"),
    "MFA_TOTP_REMOVED": ("Authenticator app removed", "info"),
    "MFA_TOTP_RESET": ("Authenticator app reset", "info"),
}
# Administrative audit actions (target_type="user") relevant to sign-in.
_ADMIN_AUTH_EVENT_LABELS: dict[str, str] = {
    "user.sessions_revoked": "All sessions revoked by an administrator",
    "user.password_reset_sent": "Password-reset email sent by an administrator",
    "user.password_setup_sent": "Password-setup email sent by an administrator",
    "user.anonymised_auth_cleanup": "Terminal authentication cleanup completed by an administrator",
    "user.anonymised_external_identity_cleanup": (
        "Historical sign-in association removed by an administrator"
    ),
    "user.suspended": "Suspended by an administrator",
    "user.reactivated": "Reactivated by an administrator",
    "user.external_identity_disconnected": "Sign-in provider disconnected by an administrator",
    "MFA_USER_FORCED": "MFA required by an administrator",
    "MFA_USER_FORCE_REMOVED": "MFA requirement removed by an administrator",
    "MFA_USER_POLICY_CHANGED": "MFA policy changed by an administrator",
}
_PROVIDER_NAMES = {
    ExternalIdentityProvider.apple: "Apple",
    ExternalIdentityProvider.google: "Google",
}
RECENT_AUTH_EVENT_LIMIT = 10
# Notification type sent to the user after an administrative disconnect.
SIGN_IN_METHOD_DISCONNECTED = "account.sign_in_method_disconnected"


@router.get("/users/{user_id}/authentication")
async def user_authentication_summary(
    user_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*SUPPORT, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Operational sign-in status for support: which methods exist, counts
    and timestamps only. Never returns provider subjects, provider email,
    tokens, credential material, push tokens or device identifiers."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    now = datetime.now(UTC)
    terminal = user.anonymised_at is not None
    identities = {
        row.provider: row
        for row in await db.scalars(
            select(ExternalIdentity).where(ExternalIdentity.user_id == user_id)
        )
    }
    password = await db.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user_id))
    passkey_count, passkey_last_used = (
        await db.execute(
            select(func.count(UserPasskey.id), func.max(UserPasskey.last_used_at)).where(
                UserPasskey.user_id == user_id, UserPasskey.revoked_at.is_(None)
            )
        )
    ).one()
    active_sessions, last_session_seen = (
        await db.execute(
            select(func.count(Session.id), func.max(Session.last_seen_at)).where(
                Session.user_id == user_id,
                Session.revoked_at.is_(None),
                Session.expires_at > now,
            )
        )
    ).one()
    trusted_devices = await db.scalar(
        select(func.count(TrustedDevice.id)).where(
            TrustedDevice.user_id == user_id,
            TrustedDevice.revoked_at.is_(None),
            TrustedDevice.expires_at > now,
        )
    )
    native_rows = (
        await db.execute(
            select(
                NativePushDevice.platform,
                NativePushDevice.apns_environment,
                NativePushDevice.disabled_at,
                NativePushDevice.last_seen_at,
            ).where(NativePushDevice.user_id == user_id)
        )
    ).all()
    native_apps = []
    for platform_key, label in (("ios", "iOS"), ("android", "Android")):
        rows = [row for row in native_rows if row.platform == platform_key]
        active = [row for row in rows if row.disabled_at is None]
        seen = [row.last_seen_at for row in rows if row.last_seen_at is not None]
        native_apps.append(
            {
                "platform": platform_key,
                "label": label,
                "active_registrations": len(active),
                "disabled_registrations": len(rows) - len(active),
                "push_environments": sorted(
                    {row.apns_environment for row in active if row.apns_environment}
                ),
                "last_seen_at": max(seen) if seen else None,
            }
        )
    web_push_active = await db.scalar(
        select(func.count(PushSubscription.id)).where(
            PushSubscription.user_id == user_id, PushSubscription.disabled_at.is_(None)
        )
    )

    user_events = (
        await db.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.actor_user_id == user_id,
                AuditEvent.action.in_(list(_USER_AUTH_EVENT_LABELS)),
            )
            .order_by(AuditEvent.created_at.desc())
            .limit(RECENT_AUTH_EVENT_LIMIT)
        )
    ).all()
    admin_events = (
        await db.scalars(
            select(AdministrativeAuditEvent)
            .where(
                AdministrativeAuditEvent.target_type == "user",
                AdministrativeAuditEvent.target_id == user_id,
                AdministrativeAuditEvent.action.in_(list(_ADMIN_AUTH_EVENT_LABELS)),
                # Refused attempts stay in the full PCC audit log.
                AdministrativeAuditEvent.outcome == "succeeded",
            )
            .order_by(AdministrativeAuditEvent.created_at.desc())
            .limit(RECENT_AUTH_EVENT_LIMIT)
        )
    ).all()
    events: list[dict[str, Any]] = [
        {
            "label": _USER_AUTH_EVENT_LABELS[row.action][0],
            "outcome": _USER_AUTH_EVENT_LABELS[row.action][1],
            "initiated_by": "user",
            "occurred_at": row.created_at,
        }
        for row in user_events
    ]
    for row in admin_events:
        label = _ADMIN_AUTH_EVENT_LABELS[row.action]
        provider_value = (row.new_values or {}).get("provider")
        if row.action in {
            "user.external_identity_disconnected",
            "user.anonymised_external_identity_cleanup",
        } and provider_value in {item.value for item in _PROVIDER_NAMES}:
            label = f"{_PROVIDER_NAMES[ExternalIdentityProvider(provider_value)]} " + (
                "historical association removed by an administrator"
                if row.action == "user.anonymised_external_identity_cleanup"
                else "disconnected by an administrator"
            )
        events.append(
            {
                "label": label,
                "outcome": "success",
                "initiated_by": "administrator",
                "occurred_at": row.created_at,
            }
        )
    events.sort(key=lambda item: item["occurred_at"], reverse=True)

    return {
        "account_lifecycle": _user_presentation_lifecycle(user),
        "authentication_disabled": terminal,
        "providers": [
            {
                "provider": provider.value,
                "name": name,
                "connected": provider in identities,
                "connected_at": identities[provider].linked_at if provider in identities else None,
                # Set when the identity is linked and on every successful
                # sign-in with that provider (touch_external_identity).
                "last_used_at": identities[provider].last_used_at
                if provider in identities
                else None,
                "enabled_in_environment": external_auth_provider_status(
                    settings, provider.value
                ).enabled,
            }
            for provider, name in _PROVIDER_NAMES.items()
        ],
        "password": {
            "available": password is not None,
            "changed_at": password.password_changed_at if password else None,
        },
        "passkeys": {"count": passkey_count, "last_used_at": passkey_last_used},
        "sessions": {
            "active_sessions": active_sessions,
            "trusted_devices": trusted_devices or 0,
            "last_session_activity_at": last_session_seen,
        },
        "native_apps": native_apps,
        "web_push_subscriptions": web_push_active or 0,
        "recent_events": events[:RECENT_AUTH_EVENT_LIMIT],
    }


@router.post("/users/{user_id}/anonymised-auth-cleanup/{provider}")
async def cleanup_anonymised_user_provider(
    user_id: uuid.UUID,
    provider: ExternalIdentityProvider,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(
        require_roles(PlatformRole.owner, PlatformRole.administrator, PlatformRole.security)
    ),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Remove one Apple/Google link from an already-anonymised account.

    This terminal-account exception is intentionally not routed through the
    normal provider unlink endpoint, whose last-usable-sign-in protection must
    continue to apply to active and archived accounts.
    """
    require_recent_auth(context, settings)
    removed = await unlink_anonymised_external_identity(
        db, request, user_id=user_id, provider=provider
    )
    provider_name = _PROVIDER_NAMES[provider]
    if removed is None:
        user = await db.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
        if user.anonymised_at is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Historical provider cleanup is only available for anonymised users.",
            )
        return {
            "message": (
                f"{provider_name} sign-in is not connected to this anonymised account. "
                "Nothing was changed."
            ),
            "changed": False,
        }
    platform_audit(
        db,
        request,
        context,
        "user.anonymised_external_identity_cleanup",
        "user",
        user_id,
        reason=body.reason,
        previous={"provider": provider.value, "connected": True},
        new={"provider": provider.value, "connected": False},
    )
    await db.commit()
    return {
        "message": f"{provider_name} historical sign-in association was removed.",
        "changed": True,
    }


@router.post("/users/{user_id}/sign-in-methods/{provider}/disconnect")
async def disconnect_user_sign_in_provider(
    user_id: uuid.UUID,
    provider: ExternalIdentityProvider,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Administrative unlink of an Apple/Google identity from a MyKhaya
    account, through the provider-neutral identity service and its
    last-usable-sign-in protection. It does not revoke OAuth grants at the
    provider, change the provider account, end sessions, or touch the
    user's Homes, data or subscription. Idempotent: an identity that is
    already disconnected is reported as such, and the user is notified only
    when something was actually disconnected."""
    require_recent_auth(context, settings)
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    first_name = (user.display_name or "there").split(" ", 1)[0]
    name = _PROVIDER_NAMES[provider]
    try:
        removed = await unlink_external_identity(
            db,
            request,
            user_id=user_id,
            provider=provider,
            settings=settings,
            administrator_initiated=True,
        )
    except ExternalIdentityNotFound:
        # Nothing was written; the request session ends without a commit.
        return {
            "message": f"{name} sign-in is not connected to this account. Nothing was changed.",
            "changed": False,
        }
    except LastAuthenticationMethodError:
        # The service raises before deleting anything, so only the refusal
        # is committed (which also releases the User row lock).
        platform_audit(
            db,
            request,
            context,
            "user.external_identity_disconnected",
            "user",
            user_id,
            outcome="failed",
            reason=body.reason,
            new={"provider": provider.value},
            failure_category="last_sign_in_method",
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{name} is this user's only way to sign in, so it cannot be disconnected. "
            "The user must add a password, passkey or another provider first.",
        ) from None
    platform_audit(
        db,
        request,
        context,
        "user.external_identity_disconnected",
        "user",
        user_id,
        reason=body.reason,
        previous={"provider": provider.value, "connected": True},
        new={"provider": provider.value, "connected": False},
    )
    # Unique per linked identity row, so a retry can never notify twice.
    notification_key = f"{SIGN_IN_METHOD_DISCONNECTED}:{removed.id}"
    disconnected_at = datetime.now(UTC)
    await db.commit()

    # The disconnection is committed above and stands on its own. The
    # security email is queued separately: a failure here is logged and
    # reported, never allowed to reverse the disconnection. Delivery itself
    # runs later in the worker via the outbox, with its own retries.
    notified = await _queue_sign_in_method_disconnected_email(
        db,
        settings,
        user_id=user_id,
        first_name=first_name,
        provider_name=name,
        disconnected_at=disconnected_at,
        idempotency_key=notification_key,
    )
    return {
        "message": f"{name} sign-in was disconnected from this MyKhaya account. "
        + (
            "The user has been sent a security email."
            if notified
            else "The security email could not be queued; tell the user directly."
        ),
        "changed": True,
        "user_notified": notified,
    }


async def _queue_sign_in_method_disconnected_email(
    db: AsyncSession,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    first_name: str,
    provider_name: str,
    disconnected_at: datetime,
    idempotency_key: str,
) -> bool:
    try:
        subject, message, html = await render_notification_email(
            db,
            settings,
            SIGN_IN_METHOD_DISCONNECTED,
            {
                "user_first_name": first_name,
                "provider_name": provider_name,
                "disconnected_at": f"{disconnected_at.day} {disconnected_at:%B %Y, %H:%M} UTC",
                "support_email": settings.smtp_reply_to or settings.email_from,
            },
        )
        await notify(
            db,
            settings=settings,
            recipient_user_id=user_id,
            notification_type=SIGN_IN_METHOD_DISCONNECTED,
            title=subject,
            body=message,
            html_body=html,
            idempotency_key=idempotency_key,
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001 - must never undo the committed unlink
        await db.rollback()
        log.warning(
            "user.sign_in_method_disconnect_notification_failed",
            user_id=str(user_id),
            error=type(exc).__name__,
        )
        return False
    return True


async def _user_state_action(
    user_id: uuid.UUID,
    active: bool,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext,
    db: AsyncSession,
    settings: Settings,
) -> dict[str, str]:
    require_recent_auth(context, settings)
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    if active:
        if user.archived_at is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This user is archived. Restore the user instead."
            )
        previous = user.is_active
        user.is_active = True
        user.suspended_at = None
    else:
        try:
            previous_lifecycle = await _apply_user_disable(db, user)
        except LifecycleActionError as error:
            raise HTTPException(status.HTTP_409_CONFLICT, error.message) from error
        previous = previous_lifecycle == "active"
    platform_audit(
        db,
        request,
        context,
        "user.reactivated" if active else "user.suspended",
        "user",
        user.id,
        reason=body.reason,
        previous={"active": previous},
        new={"active": active},
    )
    await db.commit()
    return {"message": "User reactivated." if active else "User suspended and sessions revoked."}


@router.post("/users/{user_id}/suspend")
async def suspend_user(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    return await _user_state_action(user_id, False, body, request, context, db, settings)


@router.post("/users/{user_id}/reactivate")
async def reactivate_user(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    return await _user_state_action(user_id, True, body, request, context, db, settings)


@router.post("/users/{user_id}/archive")
async def archive_user(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Retire a User account: distinct from Disabled (suspend_user) — see the
    three-state model in migration 0053_lifecycle_archived_state. Archiving
    an already-archived user is a safe idempotent success (re-stamps
    archived_at), matching suspend_user's existing behaviour for an
    already-suspended user rather than introducing a new error case."""
    require_recent_auth(context, settings)
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    previous_lifecycle = await _apply_user_archive(db, user)
    assert user.archived_at is not None  # _apply_user_archive always sets it
    platform_audit(
        db,
        request,
        context,
        "user.archived",
        "user",
        user.id,
        reason=body.reason,
        previous={"lifecycle": previous_lifecycle},
        new={"lifecycle": "archived", "archived_at": user.archived_at.isoformat()},
    )
    await db.commit()
    return {"message": "User archived and sessions revoked."}


@router.post("/users/{user_id}/restore")
async def restore_user(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Restore an archived User to Active. Deliberately separate from
    reactivate_user (which now refuses an archived user) so Disabled and
    Archived never collapse back into one state. Sessions/trusted devices
    revoked while archived stay revoked — the user must authenticate
    normally again, the same as after a suspend."""
    require_recent_auth(context, settings)
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    if user.archived_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This user is not archived.")
    if user.anonymised_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This user has been anonymised and cannot be restored.",
        )
    user.is_active = True
    user.suspended_at = None
    user.archived_at = None
    platform_audit(
        db,
        request,
        context,
        "user.restored",
        "user",
        user.id,
        reason=body.reason,
        previous={"lifecycle": "archived"},
        new={"lifecycle": "active"},
    )
    await db.commit()
    return {"message": "User restored to Active."}


_USER_ANONYMISE_BLOCKER_MESSAGES = {
    "not_archived": "This user must be Archived before they can be anonymised.",
    "already_anonymised": "This user has already been anonymised.",
    "last_home_admin": "Assign another Home Admin before anonymising this user.",
    "billing_owner_of_non_free_subscription": (
        "This person is the billing owner of a paid subscription. "
        "Reassign billing ownership before anonymising them."
    ),
}


async def _user_anonymise_blockers(db: AsyncSession, user: User) -> list[str]:
    """Slice 5B — every reason `anonymise_user` would refuse, computed
    up front (rather than fail-fast) so both the mutation and the read-only
    eligibility preflight report the exact same set. Mirrors Slice 2's
    last-Home-Admin and billing-owner guards exactly, applied across every
    Home the user currently belongs to rather than just one Move Member
    source Home."""
    blockers: list[str] = []
    if user.archived_at is None:
        blockers.append("not_archived")
    if user.anonymised_at is not None:
        blockers.append("already_anonymised")

    active_memberships = (
        await db.scalars(
            select(Membership).where(Membership.user_id == user.id, Membership.removed_at.is_(None))
        )
    ).all()
    for membership in active_memberships:
        if membership.relationship != HouseholdRelationship.home_admin:
            continue
        other_active_members = (
            await db.scalar(
                select(func.count(Membership.id)).where(
                    Membership.group_id == membership.group_id,
                    Membership.user_id != user.id,
                    Membership.removed_at.is_(None),
                )
            )
            or 0
        )
        if other_active_members > 0 and await home_admin_count(db, membership.group_id) <= 1:
            blockers.append("last_home_admin")
            break

    non_free_billing = await db.scalar(
        select(HomeSubscription.id).where(
            HomeSubscription.billing_owner_user_id == user.id,
            HomeSubscription.plan != SubscriptionPlan.free,
        )
    )
    if non_free_billing is not None:
        blockers.append("billing_owner_of_non_free_subscription")

    return blockers


async def _cleanup_terminal_user_auth(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> None:
    """Idempotently remove or revoke every terminal user's auth artefact."""
    await db.execute(delete(AuthIdentity).where(AuthIdentity.user_id == user_id))
    await db.execute(delete(ExternalIdentity).where(ExternalIdentity.user_id == user_id))
    await db.execute(delete(UserMfaMethodRecord).where(UserMfaMethodRecord.user_id == user_id))
    await db.execute(delete(MfaEmailChallenge).where(MfaEmailChallenge.user_id == user_id))
    await db.execute(delete(UserPasskey).where(UserPasskey.user_id == user_id))
    await db.execute(delete(PushSubscription).where(PushSubscription.user_id == user_id))
    await db.execute(delete(NativePushDevice).where(NativePushDevice.user_id == user_id))
    await db.execute(delete(ProductUsageEvent).where(ProductUsageEvent.user_id == user_id))
    await db.execute(delete(ActionToken).where(ActionToken.user_id == user_id))
    await db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.execute(
        update(TrustedDevice)
        .where(TrustedDevice.user_id == user_id, TrustedDevice.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def _apply_user_anonymise(db: AsyncSession, user: User) -> tuple[str, int, str | None]:
    """Mutates `user` and its dependent rows in place. Returns
    (previous_lifecycle, memberships_removed_count, previous_avatar_key —
    the caller deletes the file itself, best-effort, after commit). Does
    not write audit or commit — the caller owns both."""
    previous_lifecycle = _lifecycle_state(user.is_active, user.archived_at)
    now = datetime.now(UTC)

    # Membership (Slice 5B §5 — amends Slice 5A): preserve every row, but an
    # anonymised user must not remain an active member of anything.
    active_memberships = (
        await db.scalars(
            select(Membership).where(Membership.user_id == user.id, Membership.removed_at.is_(None))
        )
    ).all()
    for membership in active_memberships:
        membership.removed_at = now

    # Auth/session/device data — hard-deleted where there is no "revoke"
    # concept at all (password hash, passkey, device token, one-time
    # token), revoked using the existing suspend/archive mechanism where
    # one already exists (Session/TrustedDevice) rather than inventing a
    # second one.
    await _cleanup_terminal_user_auth(db, user.id, now)

    # Personal preferences with no historical value: removed outright.
    await clear_user_theme_preferences(db, user.id)

    # PII — overwritten, never fabricated; the tombstone email format
    # mirrors the existing mykhaya.routers.children.anonymise_child
    # convention exactly.
    previous_avatar_key = user.avatar_key
    user.display_name = "Deleted user"
    user.email = f"deleted-{user.id}@removed.mykhaya.invalid"
    user.avatar_key = None
    user.avatar_updated_at = None
    user.birth_month = None
    user.birth_day = None
    user.birth_year = None
    user.country_code = None
    user.country_reminder_dismissed_at = None

    # Lifecycle: anonymised implies archived implies disabled — never set
    # is_active=True with anonymised_at set.
    user.is_active = False
    if user.suspended_at is None:
        user.suspended_at = now
    if user.archived_at is None:
        user.archived_at = now
    user.anonymised_at = now

    return previous_lifecycle, len(active_memberships), previous_avatar_key


@router.get("/users/{user_id}/anonymise/eligibility", response_model=AnonymiseEligibilityResponse)
async def user_anonymise_eligibility(
    user_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> AnonymiseEligibilityResponse:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    blockers = await _user_anonymise_blockers(db, user)
    return AnonymiseEligibilityResponse(eligible=not blockers, blockers=blockers)


@router.post("/users/{user_id}/anonymise")
async def anonymise_user(
    user_id: uuid.UUID,
    body: AnonymiseUserRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """PCC "Anonymise user" (Slice 5B). Irreversible — see restore_user's
    anonymised_at guard. Never records the pre-anonymisation email/display
    name/avatar in the audit event (Slice 5B §11 — a deliberate amendment
    to Slice 5A's snapshot-before-delete proposal, since that would
    preserve exactly the PII this action exists to erase)."""
    require_recent_auth(context, settings)
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    if body.confirmation_text != user.email:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Confirmation text does not match this user's current email.",
        )
    blockers = await _user_anonymise_blockers(db, user)
    if blockers:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            _USER_ANONYMISE_BLOCKER_MESSAGES.get(
                blockers[0], "This user cannot be anonymised right now."
            ),
        )

    previous_lifecycle, removed_membership_count, previous_avatar_key = await _apply_user_anonymise(
        db, user
    )
    platform_audit(
        db,
        request,
        context,
        "user.anonymised",
        "user",
        user.id,
        reason=body.reason,
        previous={"lifecycle": previous_lifecycle},
        new={
            "lifecycle": "anonymised",
            "anonymised_at": user.anonymised_at.isoformat() if user.anonymised_at else None,
            "fields_anonymised": [
                "display_name",
                "email",
                "avatar_key",
                "birth_month",
                "birth_day",
                "birth_year",
                "country_code",
            ],
            "memberships_removed": removed_membership_count,
        },
    )
    await db.commit()

    if previous_avatar_key:
        storage = get_avatar_storage(settings)
        try:
            await storage.delete(previous_avatar_key)
        except OSError:  # cleanup best-effort, never fail the request
            await log.awarning("avatar_cleanup_failed", user_id=str(user_id))

    return {"message": "User anonymised."}


@router.post("/users/{user_id}/anonymised-auth-cleanup")
async def cleanup_anonymised_user_auth(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Repair auth artefacts left by anonymisations before the full cleanup."""
    require_recent_auth(context, settings)
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    if user.anonymised_at is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Authentication cleanup is only available for anonymised users.",
        )
    now = datetime.now(UTC)
    await _cleanup_terminal_user_auth(db, user.id, now)
    platform_audit(
        db,
        request,
        context,
        "user.anonymised_auth_cleanup",
        "user",
        user.id,
        reason=body.reason,
        previous={"lifecycle": "anonymised"},
        new={"authentication_cleanup": "completed"},
    )
    await db.commit()
    return {"message": "Anonymised-user authentication cleanup completed."}


@router.post("/users/bulk-lifecycle", response_model=BulkLifecycleResponse)
async def bulk_user_lifecycle(
    body: BulkLifecycleRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkLifecycleResponse:
    """PCC → Account & Home Cleanup (Slice 4) — bulk Disable/Archive for
    Users. Applies the exact same _apply_user_disable/_apply_user_archive
    transitions suspend_user/archive_user use, once per target, each in its
    own commit so one bad id can never roll back an already-succeeded one.
    Every id is re-validated here regardless of what the cleanup UI already
    filtered client-side. Deliberately excludes reactivate/restore — see
    BulkLifecycleRequest's docstring."""
    require_recent_auth(context, settings)
    batch_id = uuid.uuid4()
    succeeded: list[uuid.UUID] = []
    failed: list[BulkLifecycleFailure] = []
    seen: set[uuid.UUID] = set()
    for user_id in body.ids:
        if user_id in seen:
            continue
        seen.add(user_id)
        user = await db.get(User, user_id, with_for_update=True)
        if user is None:
            failed.append(
                BulkLifecycleFailure(
                    id=user_id, code="not_found", message="That user could not be found."
                )
            )
            continue
        try:
            if body.action == "disable":
                previous_lifecycle = await _apply_user_disable(db, user)
                new_lifecycle, audit_action = "disabled", "user.suspended"
            else:
                previous_lifecycle = await _apply_user_archive(db, user)
                new_lifecycle, audit_action = "archived", "user.archived"
        except LifecycleActionError as error:
            # Nothing was mutated before the guard raised, so there is
            # nothing to roll back — and rolling back here would expire
            # context.administrator (loaded on this same session), breaking
            # platform_audit() for every target processed afterwards.
            failed.append(BulkLifecycleFailure(id=user_id, code=error.code, message=error.message))
            continue
        platform_audit(
            db,
            request,
            context,
            audit_action,
            "user",
            user.id,
            reason=body.reason,
            previous={"lifecycle": previous_lifecycle},
            new={"lifecycle": new_lifecycle, "batch_id": str(batch_id)},
        )
        await db.commit()
        succeeded.append(user_id)
    return BulkLifecycleResponse(succeeded=succeeded, failed=failed)


_MOVE_MEMBER_ALLOWED_RELATIONSHIPS = {
    HouseholdRelationship.home_admin,
    HouseholdRelationship.partner,
    HouseholdRelationship.adult,
}


@router.post("/users/{user_id}/move-home")
async def move_member(
    user_id: uuid.UUID,
    body: MoveMemberRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Move an existing user's active membership from one Home to another —
    the PCC recovery path for "User B independently created their own Home
    when they should have joined User A's" (see Slice 2 of the Home
    membership/lifecycle work). A *membership transfer*, never a Home-data
    merge: calendars/events/lists/routines/reminders/invitations/audit
    history all stay put on the source Home. Mirrors the same
    membership-creation shape routers.invitations.accept() and
    routers.groups.approve_join_request() already use (role/permission
    derived from relationship, colour assignment, Personal Calendar
    provisioning, reuse-if-historically-removed via Membership's
    (group_id, user_id) unique constraint) — kept as its own explicit block
    here rather than extracted into a shared helper, so this PCC-only path
    stays independently reviewable from the two existing consumer-facing
    ones it deliberately parallels."""
    require_recent_auth(context, settings)

    if body.source_group_id == body.destination_group_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Source and destination Home must be different."
        )
    if body.destination_relationship not in _MOVE_MEMBER_ALLOWED_RELATIONSHIPS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Choose Home Admin, Partner or Adult as the destination relationship.",
        )

    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    source_group = await db.get(Group, body.source_group_id, with_for_update=True)
    if source_group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That source Home could not be found.")
    destination_group = await db.get(Group, body.destination_group_id, with_for_update=True)
    if destination_group is None or not destination_group.is_active:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "The destination Home could not be found or is not active.",
        )

    source_membership = await db.scalar(
        select(Membership)
        .where(
            Membership.group_id == body.source_group_id,
            Membership.user_id == user_id,
            Membership.removed_at.is_(None),
        )
        .with_for_update()
    )
    if source_membership is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That user is not an active member of the source Home."
        )
    if source_membership.relationship == HouseholdRelationship.child:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Managed Child accounts cannot be moved with this workflow.",
        )
    previous_relationship = source_membership.relationship
    previous_role = source_membership.role

    # Sole-Home-Admin protection — reuses the exact same primitive
    # routers.groups.update_member/remove_member already use. Moving the
    # sole admin of an otherwise-*empty* source Home is fine (there is no
    # one left to be orphaned); moving them while other members remain is
    # exactly the "silently remove them" case the task spec forbids.
    if previous_relationship == HouseholdRelationship.home_admin:
        other_active_members = (
            await db.scalar(
                select(func.count(Membership.id)).where(
                    Membership.group_id == body.source_group_id,
                    Membership.user_id != user_id,
                    Membership.removed_at.is_(None),
                )
            )
            or 0
        )
        if other_active_members > 0 and await home_admin_count(db, body.source_group_id) <= 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Assign another Home Admin in the source Home before moving this member.",
            )

    existing_destination_membership = await db.scalar(
        select(Membership)
        .where(Membership.group_id == body.destination_group_id, Membership.user_id == user_id)
        .with_for_update()
    )
    destination_already_active = (
        existing_destination_membership is not None
        and existing_destination_membership.removed_at is None
    )
    if destination_already_active:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That user is already an active member of the destination Home.",
        )

    # Race-safe destination member-limit check — identical shape/lock bucket
    # to invitations.accept() and routers.groups.approve_join_request().
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"members:{body.destination_group_id}"},
    )
    destination_member_count = (
        await db.scalar(
            select(func.count(Membership.id)).where(
                Membership.group_id == body.destination_group_id, Membership.removed_at.is_(None)
            )
        )
        or 0
    )
    await require_within_limit(
        db, body.destination_group_id, "home.max_members", destination_member_count
    )

    # Billing-owner safety: billing_owner_user_id is informational-only on
    # Free (see HomeSubscription's own docstring) but real for a paid or
    # complimentary Home — moving that person out without reassigning it
    # first would leave the source Home's subscription pointing at a
    # non-member. Never silently transferred/reassigned/cancelled here.
    source_subscription = await get_home_subscription(db, body.source_group_id)
    if (
        source_subscription is not None
        and source_subscription.billing_owner_user_id == user_id
        and source_subscription.plan != SubscriptionPlan.free
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This person is the billing owner of the source Home's "
            f"{source_subscription.plan.value} subscription. Reassign billing ownership "
            "before moving them.",
        )

    role = legacy_role(body.destination_relationship)
    permission_profile = default_profile(body.destination_relationship)
    if existing_destination_membership is None:
        destination_membership = Membership(
            group_id=body.destination_group_id,
            user_id=user_id,
            role=role,
            relationship=body.destination_relationship,
            permission_profile=permission_profile,
            colour=await assign_member_colour(db, body.destination_group_id),
        )
        db.add(destination_membership)
    else:
        destination_membership = existing_destination_membership
        destination_membership.removed_at = None
        destination_membership.role = role
        destination_membership.relationship = body.destination_relationship
        destination_membership.permission_profile = permission_profile
        if destination_membership.colour is None:
            destination_membership.colour = await assign_member_colour(
                db, body.destination_group_id
            )
    await ensure_personal_calendar(db, body.destination_group_id, user_id)

    source_membership.removed_at = datetime.now(UTC)

    # A pending join-code request the user already had for the destination
    # Home is now moot — the PCC move establishes membership directly. Only
    # ever touches a request for *this* (destination, user) pair; unrelated
    # invitations/requests for either Home are never touched (see task
    # spec's "do not silently destroy unrelated invitations").
    pending_destination_request = await db.scalar(
        select(HomeJoinRequest).where(
            HomeJoinRequest.group_id == body.destination_group_id,
            HomeJoinRequest.user_id == user_id,
            HomeJoinRequest.status == HomeJoinRequestStatus.pending,
        )
    )
    if pending_destination_request is not None:
        pending_destination_request.status = HomeJoinRequestStatus.cancelled
        pending_destination_request.decided_at = datetime.now(UTC)

    # Source disposition — "archive_if_empty" uses the Archived lifecycle
    # state (the same transition /homes/{id}/archive performs: is_active,
    # suspended_at and archived_at all set together). A Home that still has
    # other active members is always left alone, regardless of what was
    # requested.
    await db.flush()
    source_disposition_result = "left_unchanged"
    if body.source_disposition == "archive_if_empty":
        remaining_source_members = (
            await db.scalar(
                select(func.count(Membership.id)).where(
                    Membership.group_id == body.source_group_id,
                    Membership.removed_at.is_(None),
                )
            )
            or 0
        )
        if remaining_source_members == 0:
            now = datetime.now(UTC)
            source_group.is_active = False
            source_group.suspended_at = now
            source_group.archived_at = now
            source_disposition_result = "archived_empty"

    platform_audit(
        db,
        request,
        context,
        "member.moved",
        "user",
        user_id,
        reason=body.reason,
        previous={
            "source_group_id": str(body.source_group_id),
            "relationship": previous_relationship.value,
            "role": previous_role.value,
        },
        new={
            "destination_group_id": str(body.destination_group_id),
            "relationship": body.destination_relationship.value,
            "role": role.value,
            "source_disposition": source_disposition_result,
        },
    )
    await db.commit()
    return {
        "user_id": user.id,
        "source_group_id": source_group.id,
        "destination_group_id": destination_group.id,
        "relationship": body.destination_relationship.value,
        "role": role.value,
        "source_disposition": source_disposition_result,
    }


@router.post("/users/{user_id}/revoke-sessions")
async def revoke_user_sessions(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    require_recent_auth(context, settings)
    if await db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    await db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await db.execute(
        update(TrustedDevice)
        .where(TrustedDevice.user_id == user_id, TrustedDevice.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    platform_audit(
        db, request, context, "user.sessions_revoked", "user", user_id, reason=body.reason
    )
    await db.commit()
    return {"message": "All user sessions were revoked."}


async def _enqueue_user_mail(
    user_id: uuid.UUID,
    purpose: TokenPurpose,
    action: str,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext,
    db: AsyncSession,
    settings: Settings,
) -> dict[str, str]:
    require_recent_auth(context, settings)
    if purpose in {TokenPurpose.reset_password, TokenPurpose.setup_password}:
        await enforce_rate_limit(request, settings, f"platform-password-recovery:{user_id}", 3, 900)
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    if purpose in {TokenPurpose.reset_password, TokenPurpose.setup_password}:
        if not user.is_active or user.archived_at is not None or user.anonymised_at is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Password recovery is unavailable for this account.",
            )
        if user.email_verified_at is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Password recovery requires a verified email address.",
            )
        identity = await db.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user.id))
        if (
            identity is not None
            and identity.locked_until
            and identity.locked_until > datetime.now(UTC)
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Password recovery is unavailable while this account is security-locked.",
            )
        if purpose == TokenPurpose.reset_password and identity is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "This account needs password setup.")
        if purpose == TokenPurpose.setup_password and identity is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "This account already has a password.")
    if purpose == TokenPurpose.verify_email and user.email_verified_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "That email address is already verified.")
    await db.execute(
        update(ActionToken)
        .where(
            ActionToken.user_id == user.id,
            ActionToken.purpose == purpose,
            ActionToken.consumed_at.is_(None),
        )
        .values(consumed_at=datetime.now(UTC))
    )
    token = await create_action_token(db, user.id, purpose, settings, 30)
    raw = derived_token(token.id, purpose.value, settings.secret_key.get_secret_value())
    if purpose == TokenPurpose.verify_email:
        notification_type = "email_verification"
        link = f"{settings.public_web_url}/verify-email?token={raw}"
    elif purpose == TokenPurpose.setup_password:
        notification_type = "password_setup"
        link = f"{settings.public_web_url}/setup-password?token={raw}"
    else:
        notification_type = "password_reset"
        link = f"{settings.public_web_url}/reset-password?token={raw}"
    subject, message, html = await render_notification_email(
        db, settings, notification_type, {"link": link}
    )
    await notify(
        db,
        settings=settings,
        recipient_user_id=user.id,
        notification_type=notification_type,
        title=subject,
        body=message,
        idempotency_key=f"{notification_type}:{token.id}",
        html_body=html,
    )
    platform_audit(db, request, context, action, "user", user.id, reason=body.reason)
    await db.commit()
    return {
        "message": (
            "The password setup email was queued safely."
            if purpose == TokenPurpose.setup_password
            else "The password reset email was queued safely."
        )
    }


@router.post("/users/{user_id}/resend-verification")
async def resend_verification(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    return await _enqueue_user_mail(
        user_id,
        TokenPurpose.verify_email,
        "user.verification_resent",
        body,
        request,
        context,
        db,
        settings,
    )


@router.post("/users/{user_id}/send-password-reset")
async def send_password_reset(
    user_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(
        require_roles(PlatformRole.owner, PlatformRole.administrator, PlatformRole.security)
    ),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    user = await db.get(User, user_id)
    purpose = TokenPurpose.setup_password
    if user is not None:
        identity = await db.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user.id))
        purpose = (
            TokenPurpose.reset_password if identity is not None else TokenPurpose.setup_password
        )
    return await _enqueue_user_mail(
        user_id,
        purpose,
        (
            "user.password_setup_sent"
            if purpose == TokenPurpose.setup_password
            else "user.password_reset_sent"
        ),
        body,
        request,
        context,
        db,
        settings,
    )


@router.post("/users/{user_id}/notes", status_code=status.HTTP_201_CREATED)
async def add_user_note(
    user_id: uuid.UUID,
    body: NoteRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if await db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")
    note = AdministrativeNote(
        administrator_id=context.administrator.id,
        target_type="user",
        target_id=user_id,
        body=body.body.strip(),
    )
    db.add(note)
    await db.flush()
    platform_audit(db, request, context, "user.note_added", "user", user_id)
    await db.commit()
    return {"id": note.id, "created_at": note.created_at}


@router.get("/homes", response_model=PageResponse)
async def homes(
    q: str | None = Query(default=None, max_length=100),
    active: bool | None = None,
    lifecycle: LifecycleState | None = Query(default=None),
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> PageResponse:
    filters: list[Any] = []
    if q:
        filters.append(Group.name.ilike(f"%{q.strip()}%"))
    lifecycle_filter = _lifecycle_filter(Group, lifecycle)
    if lifecycle_filter is not None:
        filters.append(lifecycle_filter)
    elif active is not None:
        filters.append(Group.is_active.is_(active))
    where = and_(*filters)
    total = await db.scalar(select(func.count(Group.id)).where(where)) or 0
    rows = (
        await db.scalars(
            select(Group)
            .where(where)
            .order_by(Group.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    items: list[dict[str, Any]] = []
    for group in rows:
        owner = (
            await db.execute(
                select(User)
                .join(Membership, Membership.user_id == User.id)
                .where(
                    Membership.group_id == group.id,
                    Membership.role == "owner",
                    Membership.removed_at.is_(None),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        member_count = (
            await db.scalar(
                select(func.count(Membership.id)).where(
                    Membership.group_id == group.id, Membership.removed_at.is_(None)
                )
            )
            or 0
        )
        invitation_count = (
            await db.scalar(
                select(func.count(Invitation.id)).where(
                    Invitation.group_id == group.id,
                    Invitation.accepted_at.is_(None),
                    Invitation.revoked_at.is_(None),
                )
            )
            or 0
        )
        items.append(
            {
                "id": group.id,
                "name": group.name,
                "owner": {"id": owner.id, "email": owner.email, "display_name": owner.display_name}
                if owner
                else None,
                "created_at": group.created_at,
                "last_activity_at": group.last_activity_at,
                "member_count": member_count,
                "invitation_count": invitation_count,
                "active": group.is_active,
                "lifecycle": _lifecycle_state(group.is_active, group.archived_at),
            }
        )
    return PageResponse(items=items, page=page, page_size=page_size, total=total)


async def _subscription_response(
    db: AsyncSession, subscription: HomeSubscription | None
) -> HomeSubscriptionResponse:
    """The one place a HomeSubscription row (or its absence) is turned into
    the Platform-Admin-facing response shape — used by home_detail,
    grant/revoke complimentary, and the Phase 2 subscription detail endpoint,
    so the effective-state resolution and the granted-by lookup can never
    drift between them."""
    granted_by_name: str | None = None
    if subscription is not None and subscription.complimentary_granted_by is not None:
        granter = await db.get(PlatformAdministrator, subscription.complimentary_granted_by)
        granted_by_name = granter.display_name if granter else None
    resolution = resolve_effective_state(subscription)
    return HomeSubscriptionResponse(
        plan=subscription.plan if subscription else SubscriptionPlan.free,
        provider=subscription.provider if subscription else SubscriptionProvider.free,
        status=subscription.status if subscription else SubscriptionStatus.active,
        billing_owner_user_id=subscription.billing_owner_user_id if subscription else None,
        external_customer_id=subscription.external_customer_id if subscription else None,
        external_subscription_id=subscription.external_subscription_id if subscription else None,
        external_price_id=subscription.external_price_id if subscription else None,
        billing_interval=subscription.billing_interval if subscription else None,
        current_period_start=subscription.current_period_start if subscription else None,
        current_period_end=subscription.current_period_end if subscription else None,
        complimentary_reason=subscription.complimentary_reason if subscription else None,
        complimentary_source=subscription.complimentary_source if subscription else None,
        complimentary_note=subscription.complimentary_note if subscription else None,
        complimentary_granted_by=subscription.complimentary_granted_by if subscription else None,
        complimentary_granted_by_display_name=granted_by_name,
        complimentary_granted_at=subscription.complimentary_granted_at if subscription else None,
        complimentary_expires_at=subscription.complimentary_expires_at if subscription else None,
        effective_plan=resolution.plan,
        effective_status_reason=resolution.reason,
    )


@router.get("/homes/{group_id}")
async def home_detail(
    group_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    members = (
        await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.group_id == group_id, Membership.removed_at.is_(None))
            .limit(200)
        )
    ).all()
    invitations = (
        await db.scalars(
            select(Invitation)
            .where(
                Invitation.group_id == group_id,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
            .limit(200)
        )
    ).all()
    overrides = (
        await db.scalars(select(FeatureOverride).where(FeatureOverride.group_id == group_id))
    ).all()
    override_by_feature = {row.feature_key.value: row.enabled for row in overrides}
    # PCC Polish Phase 1: the current optional Home modules only — the exact
    # same home_admin_manageable filter the Home Admin Module Management
    # screen itself uses (mykhaya.routers.features.feature_management), so
    # Notifications (core platform infrastructure) and External sharing (a
    # Calendar capability, not a standalone module) never appear here as if
    # they were ordinary Home modules; household_modules() already excludes
    # hidden modules (Tasks, Plans) on its own. Reuses module_state — the
    # same platform/plan/Home resolver the Home Admin screen and consumer
    # navigation listing already share — rather than a second, parallel
    # computation.
    modules = []
    for definition in household_modules():
        if not definition.home_admin_manageable or definition.release_state == ReleaseState.core:
            continue
        platform_ok, entitled, effective_enabled, blocked_by = await module_state(
            db, group_id, definition
        )
        modules.append(
            {
                "id": definition.id,
                "name": definition.name,
                "platform_enabled": platform_ok,
                "entitled": entitled,
                # None = no Home override row (inherits platform/plan) —
                # distinct from a row that explicitly says enabled=False,
                # even though both can currently resolve to the same
                # effective_enabled. See mykhaya.features.is_feature_enabled.
                "home_override": override_by_feature.get(definition.id),
                "effective_enabled": effective_enabled,
                "blocked_by": blocked_by,
                "toggleable": definition.household_toggleable,
            }
        )
    notes = (
        await db.scalars(
            select(AdministrativeNote)
            .where(
                AdministrativeNote.target_type == "home",
                AdministrativeNote.target_id == group_id,
            )
            .order_by(AdministrativeNote.created_at.desc())
            .limit(50)
        )
    ).all()
    subscription = await get_home_subscription(db, group_id)
    beta = await db.execute(
        select(BetaEnrollment, BetaProgramme, User)
        .join(BetaProgramme, BetaProgramme.id == BetaEnrollment.programme_id)
        .join(User, User.id == BetaEnrollment.joined_user_id)
        .where(BetaEnrollment.home_id == group_id)
    )
    beta_row = beta.first()
    platform_policy, platform_methods = await _consumer_platform_values(db)
    home_policy = group.mfa_policy.value
    home_effective = (
        "required" if home_policy == "required" or platform_policy == "required" else "optional"
    )
    return {
        "id": group.id,
        "name": group.name,
        "created_at": group.created_at,
        "last_activity_at": group.last_activity_at,
        "active": group.is_active,
        "lifecycle": _lifecycle_state(group.is_active, group.archived_at),
        "subscription": await _subscription_response(db, subscription),
        "founding_beta": (
            {
                "programme": beta_row[1].name,
                "slug": beta_row[1].slug,
                "joined_at": beta_row[0].joined_at,
                "joined_by": beta_row[2].display_name,
                "terms_version": beta_row[0].terms_version,
                "entitlement_source": subscription.complimentary_source if subscription else None,
                "capacity_exempt": beta_row[0].capacity_exempt,
                "complimentary_ultimate": bool(
                    subscription and subscription.complimentary_source == "founding_beta_lifetime"
                ),
            }
            if beta_row
            else None
        ),
        "authentication_mfa": {
            "configured": home_policy,
            "effective": home_effective,
            "source": "home" if home_policy == "required" else "platform",
            "allowed_methods": sorted(
                platform_methods
                & (
                    set(group.mfa_allowed_methods)
                    if group.mfa_allowed_methods is not None
                    else platform_methods
                )
            ),
        },
        "members": [
            {
                "user_id": user.id,
                "display_name": user.display_name,
                "email": user.email,
                "role": membership.role,
            }
            for membership, user in members
        ],
        "pending_invitations": [
            {"id": row.id, "email": row.email, "role": row.role, "expires_at": row.expires_at}
            for row in invitations
        ],
        "feature_overrides": [
            {"feature": row.feature_key, "enabled": row.enabled} for row in overrides
        ],
        "modules": modules,
        "notes": [{"id": row.id, "body": row.body, "created_at": row.created_at} for row in notes],
    }


@router.put("/homes/{group_id}/subscription/complimentary", response_model=HomeSubscriptionResponse)
async def grant_complimentary(
    group_id: uuid.UUID,
    body: GrantComplimentaryRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HomeSubscriptionResponse:
    """The only pathway that can ever set provider=complimentary — never
    reachable from any household-facing API. Complimentary access is a
    first-class MyKhaya concept (Plan: Family, Provider: Complimentary), not
    a disguised/free Stripe subscription."""
    require_recent_auth(context, settings)
    if await db.get(Group, group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    subscription = await get_home_subscription(db, group_id)
    if subscription is None:
        subscription = HomeSubscription(group_id=group_id)
        db.add(subscription)
        await db.flush()
    # A Home paying through Stripe must never silently become Complimentary
    # underneath a still-live billing relationship — that would leave the
    # customer being billed while MyKhaya says their provider is
    # Complimentary. The Stripe subscription must be genuinely cancelled
    # first (status=cancelled) before complimentary access can be granted.
    # See "Paid to complimentary transition" in
    # docs/architecture/commercial-entitlements.md.
    is_live_stripe_subscription = (
        subscription.provider == SubscriptionProvider.stripe
        and subscription.status != SubscriptionStatus.cancelled
    )
    if is_live_stripe_subscription:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This Home has an active Stripe subscription. Cancel it in Stripe (or via the "
            "Customer Portal) before granting complimentary access.",
        )
    previous = {
        "plan": subscription.plan.value,
        "provider": subscription.provider.value,
        "status": subscription.status.value,
    }
    from_plan, from_provider, from_status = (
        subscription.plan,
        subscription.provider,
        subscription.status,
    )
    subscription.plan = body.plan
    subscription.provider = SubscriptionProvider.complimentary
    # external_customer_id/external_subscription_id/external_price_id are
    # deliberately left as-is even when they belonged to a now-cancelled
    # Stripe subscription — they remain useful reconciliation history (a
    # cancelled subscription id is never reused by Stripe), and
    # billing_interval/current_period_* are cleared since they no longer
    # describe anything live.
    subscription.billing_interval = None
    subscription.current_period_start = None
    subscription.current_period_end = None
    subscription.status = SubscriptionStatus.active
    subscription.complimentary_reason = body.complimentary_reason
    subscription.complimentary_note = body.complimentary_note
    subscription.complimentary_granted_by = context.administrator.id
    subscription.complimentary_granted_at = datetime.now(UTC)
    subscription.complimentary_expires_at = body.expires_at
    await record_subscription_event(
        db,
        group_id,
        event_type="complimentary_granted",
        from_plan=from_plan,
        to_plan=subscription.plan,
        from_provider=from_provider,
        to_provider=subscription.provider,
        from_status=from_status,
        to_status=subscription.status,
        actor_administrator_id=context.administrator.id,
        reason=body.reason,
    )
    platform_audit(
        db,
        request,
        context,
        "home.complimentary_granted",
        "home",
        group_id,
        reason=body.reason,
        previous=previous,
        new={
            "plan": subscription.plan.value,
            "provider": subscription.provider.value,
            "complimentary_reason": subscription.complimentary_reason,
            "complimentary_expires_at": subscription.complimentary_expires_at.isoformat()
            if subscription.complimentary_expires_at
            else None,
        },
    )
    await db.commit()
    return await _subscription_response(db, subscription)


@router.delete(
    "/homes/{group_id}/subscription/complimentary", response_model=HomeSubscriptionResponse
)
async def revoke_complimentary(
    group_id: uuid.UUID,
    body: RevokeComplimentaryRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HomeSubscriptionResponse:
    """Returns the Home to Free/free — does not delete any Home data (see
    "Safe downgrade principles" in docs/architecture/commercial-entitlements.md)."""
    require_recent_auth(context, settings)
    if await db.get(Group, group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    subscription = await get_home_subscription(db, group_id)
    if subscription is None or subscription.provider != SubscriptionProvider.complimentary:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This Home does not have complimentary access."
        )
    # This row represents complimentary-only access. Paid Stripe Homes are
    # rejected above and therefore retain their commercial state unchanged.
    await revoke_complimentary_access(
        db,
        subscription,
        actor_administrator_id=context.administrator.id,
        reason=body.reason,
    )
    platform_audit(
        db, request, context, "home.complimentary_revoked", "home", group_id, reason=body.reason
    )
    await db.commit()
    return await _subscription_response(db, subscription)


@router.get("/subscriptions/webhook-health", response_model=StripeWebhookHealthResponse)
async def subscriptions_webhook_health(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeWebhookHealthResponse:
    """Operational visibility into Stripe webhook processing (Phase 7) —
    never the raw payload, only enough for an operator to answer "are
    webhooks flowing, and what's failed recently." See
    docs/architecture/commercial-entitlements.md#webhook-observability."""
    snapshot = await current_platform_health(db, settings)
    webhook = snapshot.stripe_webhook
    recent_events = (
        await db.scalars(
            select(StripeWebhookEvent).order_by(StripeWebhookEvent.received_at.desc()).limit(20)
        )
    ).all()
    recent_failures = (
        await db.scalars(
            select(StripeWebhookFailure).order_by(StripeWebhookFailure.occurred_at.desc()).limit(20)
        )
    ).all()
    paid_homes = int(
        await db.scalar(
            select(func.count(HomeSubscription.id)).where(
                HomeSubscription.provider == SubscriptionProvider.stripe,
                HomeSubscription.status.in_(
                    (SubscriptionStatus.active, SubscriptionStatus.cancel_at_period_end)
                ),
            )
        )
        or 0
    )
    return StripeWebhookHealthResponse(
        configured=webhook.configured,
        state=webhook.state,
        reason=webhook.reason,
        last_event_at=webhook.last_event_at,
        recent_failure_count=webhook.recent_failure_count,
        mode=webhook.mode,
        source=webhook.source,
        paid_homes=paid_homes,
        recent_events=[
            WebhookEventSummary(
                id=row.id,
                stripe_event_id=row.stripe_event_id,
                event_type=row.event_type,
                received_at=row.received_at,
                outcome=row.outcome,
            )
            for row in recent_events
        ],
        recent_failures=[
            WebhookFailureSummary(
                id=row.id,
                stripe_event_id=row.stripe_event_id,
                event_type=row.event_type,
                error_message=row.error_message,
                occurred_at=row.occurred_at,
            )
            for row in recent_failures
        ],
    )


async def _stripe_webhook_ip_security_response(
    db: AsyncSession, settings: Settings
) -> StripeWebhookIpSecurityResponse:
    row = await get_security_settings(db)
    now = datetime.now(UTC)
    blocked_24h = int(
        await db.scalar(
            select(func.count(SecurityEvent.id)).where(
                SecurityEvent.event_type == "stripe_webhook_ip_blocked",
                SecurityEvent.created_at >= now - timedelta(hours=24),
            )
        )
        or 0
    )
    return StripeWebhookIpSecurityResponse(
        mode=row.mode.value if row else "monitoring",
        stale=security_stale(row, now),
        trusted_ips=list(row.trusted_ips) if row else [],
        sync_interval_hours=int(SYNC_INTERVAL.total_seconds() // 3600),
        stale_after_hours=int(STALE_AFTER.total_seconds() // 3600),
        last_sync_attempt_at=row.last_sync_attempt_at if row else None,
        last_successful_sync_at=row.last_successful_sync_at if row else None,
        last_sync_error=row.last_sync_error if row else None,
        blocked_request_count=row.blocked_request_count if row else 0,
        blocked_requests_24h=blocked_24h,
        last_blocked_at=row.last_blocked_at if row else None,
        proxy_trust_configured=bool(settings.trusted_proxy_cidrs),
        source_ip_method=(
            "socket peer; X-Forwarded-For is accepted only from configured trusted proxy CIDRs"
        ),
    )


@router.get("/subscriptions/webhook-security", response_model=StripeWebhookIpSecurityResponse)
async def subscriptions_webhook_security(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeWebhookIpSecurityResponse:
    return await _stripe_webhook_ip_security_response(db, settings)


@router.patch("/subscriptions/webhook-security", response_model=StripeWebhookIpSecurityResponse)
async def update_subscriptions_webhook_security(
    body: StripeWebhookIpSecurityUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeWebhookIpSecurityResponse:
    require_recent_auth(context, settings)
    row = await get_security_settings(db)
    if row is None:
        row = StripeWebhookIpSecuritySettings()
        db.add(row)
        await db.flush()
    if body.mode == "enforcement":
        if not settings.trusted_proxy_cidrs:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Configure trusted proxy CIDRs and verify client-IP resolution "
                "before enabling enforcement.",
            )
        if security_stale(row, datetime.now(UTC)):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Refresh the Stripe IP feed successfully before enabling enforcement.",
            )
    previous_mode = row.mode.value
    row.mode = StripeWebhookIpSecurityMode(body.mode)
    row.updated_by_administrator_id = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "stripe_webhook_ip_security.mode_changed",
        "stripe_webhook_ip_security",
        reason=body.reason,
        previous={"mode": previous_mode},
        new={"mode": body.mode},
    )
    await db.commit()
    return await _stripe_webhook_ip_security_response(db, settings)


@router.post(
    "/subscriptions/webhook-security/refresh",
    response_model=StripeWebhookIpSecurityResponse,
)
async def refresh_subscriptions_webhook_security(
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS, PlatformRole.security)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeWebhookIpSecurityResponse:
    require_recent_auth(context, settings)
    row, updated = await sync_stripe_webhook_ips(db, force=True)
    platform_audit(
        db,
        request,
        context,
        "stripe_webhook_ip_security.feed_refreshed",
        "stripe_webhook_ip_security",
        reason=body.reason,
        outcome="succeeded" if updated else "failure",
        new={"ip_count": len(row.trusted_ips), "updated": updated},
        failure_category=None if updated else "feed_sync_failed",
    )
    await db.commit()
    if not updated:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Stripe's IP feed could not be refreshed; the last known-good list was retained.",
        )
    return await _stripe_webhook_ip_security_response(db, settings)


@router.get("/subscriptions/summary", response_model=SubscriptionSummaryResponse)
async def subscriptions_summary(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionSummaryResponse:
    """One aggregate query — every count is a SQL FILTER over a single outer
    join, not N queries or a full row fetch, so this scales as Home count
    grows. No revenue/MRR/ARR: with multiple historical Stripe Prices,
    currencies and billing intervals possibly in play, see
    SubscriptionSummaryResponse's docstring for why that figure is deferred
    rather than approximated."""
    is_stripe = HomeSubscription.provider == SubscriptionProvider.stripe
    row = (
        await db.execute(
            select(
                func.count(Group.id),
                func.count(Group.id).filter(effective_plan_sql_filter(SubscriptionPlan.free)),
                func.count(Group.id).filter(effective_plan_sql_filter(SubscriptionPlan.family)),
                func.count(Group.id).filter(
                    HomeSubscription.provider == SubscriptionProvider.complimentary
                ),
                func.count(Group.id).filter(complimentary_expired_sql_filter()),
                func.count(Group.id).filter(HomeSubscription.status == SubscriptionStatus.past_due),
                func.count(Group.id).filter(
                    HomeSubscription.status == SubscriptionStatus.cancelled
                ),
                func.count(Group.id).filter(is_stripe),
                func.count(Group.id).filter(
                    is_stripe & effective_plan_sql_filter(SubscriptionPlan.family)
                ),
                func.count(Group.id).filter(
                    is_stripe
                    & (HomeSubscription.billing_interval == BillingInterval.month)
                    & (HomeSubscription.status != SubscriptionStatus.cancelled)
                ),
                func.count(Group.id).filter(
                    is_stripe
                    & (HomeSubscription.billing_interval == BillingInterval.year)
                    & (HomeSubscription.status != SubscriptionStatus.cancelled)
                ),
                func.count(Group.id).filter(
                    is_stripe & (HomeSubscription.status == SubscriptionStatus.cancel_at_period_end)
                ),
            )
            .select_from(Group)
            .outerjoin(HomeSubscription, HomeSubscription.group_id == Group.id)
        )
    ).one()
    counts: tuple[int, int, int, int, int, int, int, int, int, int, int, int] = tuple(row)
    (
        total,
        free,
        family,
        complimentary,
        complimentary_expired,
        past_due,
        cancelled,
        stripe_total,
        stripe_active_family,
        stripe_monthly,
        stripe_annual,
        stripe_cancelling,
    ) = counts
    return SubscriptionSummaryResponse(
        total_homes=total,
        free=free,
        family=family,
        complimentary=complimentary,
        complimentary_expired=complimentary_expired,
        past_due=past_due,
        cancelled=cancelled,
        stripe_total=stripe_total,
        stripe_active_family=stripe_active_family,
        stripe_monthly=stripe_monthly,
        stripe_annual=stripe_annual,
        stripe_cancelling=stripe_cancelling,
    )


@router.get("/subscriptions", response_model=SubscriptionListResponse)
async def subscriptions(
    q: str | None = Query(default=None, max_length=100),
    effective: SubscriptionPlan | None = None,
    provider: SubscriptionProvider | None = None,
    status_filter: SubscriptionStatus | None = Query(default=None, alias="status"),
    expired_complimentary: bool | None = None,
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> SubscriptionListResponse:
    """Searchable, filterable, paginated Home listing with commercial state —
    a dedicated endpoint rather than N per-Home detail requests, since a
    Platform Control Centre operator needs to scan every Home, and MyKhaya is
    expected to hold significantly more Homes than the existing generic
    /homes listing was built to browse commercially."""
    member_counts = (
        select(Membership.group_id, func.count(Membership.id).label("member_count"))
        .where(Membership.removed_at.is_(None))
        .group_by(Membership.group_id)
        .subquery()
    )
    filters: list[Any] = []
    if q:
        filters.append(Group.name.ilike(f"%{q.strip()}%"))
    if effective is not None:
        filters.append(effective_plan_sql_filter(effective))
    if provider is not None:
        filters.append(HomeSubscription.provider == provider)
    if status_filter is not None:
        filters.append(HomeSubscription.status == status_filter)
    if expired_complimentary:
        filters.append(complimentary_expired_sql_filter())
    where = and_(*filters)
    base = (
        select(Group, HomeSubscription, func.coalesce(member_counts.c.member_count, 0))
        .select_from(Group)
        .outerjoin(HomeSubscription, HomeSubscription.group_id == Group.id)
        .outerjoin(member_counts, member_counts.c.group_id == Group.id)
        .where(where)
    )
    total = (
        await db.scalar(
            select(func.count(Group.id))
            .select_from(Group)
            .outerjoin(HomeSubscription, HomeSubscription.group_id == Group.id)
            .where(where)
        )
        or 0
    )
    rows = (
        await db.execute(
            base.order_by(Group.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).all()
    items = [
        SubscriptionListItem(
            id=group.id,
            name=group.name,
            stored_plan=subscription.plan if subscription else SubscriptionPlan.free,
            provider=subscription.provider if subscription else SubscriptionProvider.free,
            status=subscription.status if subscription else SubscriptionStatus.active,
            effective_plan=resolve_effective_plan(subscription),
            effective_status_reason=resolve_effective_state(subscription).reason,
            complimentary_expires_at=subscription.complimentary_expires_at
            if subscription
            else None,
            member_count=member_count,
            last_commercial_change=subscription.updated_at if subscription else group.created_at,
        )
        for group, subscription, member_count in rows
    ]
    return SubscriptionListResponse(items=items, page=page, page_size=page_size, total=total)


@router.get("/subscriptions/{group_id}", response_model=SubscriptionDetailResponse)
async def subscription_detail(
    group_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SubscriptionDetailResponse:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    subscription = await get_home_subscription(db, group_id)
    member_count = (
        await db.scalar(
            select(func.count(Membership.id)).where(
                Membership.group_id == group_id, Membership.removed_at.is_(None)
            )
        )
        or 0
    )
    admin_rows = (
        await db.execute(
            select(User.id, User.display_name, User.email)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.group_id == group_id,
                Membership.removed_at.is_(None),
                Membership.relationship == HouseholdRelationship.home_admin,
            )
            .limit(10)
        )
    ).all()
    history_rows = (
        await db.scalars(
            select(HomeSubscriptionEvent)
            .where(HomeSubscriptionEvent.group_id == group_id)
            .order_by(HomeSubscriptionEvent.created_at.desc())
            .limit(100)
        )
    ).all()
    actor_ids = {row.actor_administrator_id for row in history_rows if row.actor_administrator_id}
    actor_names: dict[uuid.UUID, str] = {}
    if actor_ids:
        actors = (
            await db.scalars(
                select(PlatformAdministrator).where(PlatformAdministrator.id.in_(actor_ids))
            )
        ).all()
        actor_names = {actor.id: actor.display_name for actor in actors}
    definition = plan_definition_for(resolve_effective_plan(subscription))
    webhook_rows = (
        await db.scalars(
            select(StripeWebhookEvent)
            .where(StripeWebhookEvent.group_id == group_id)
            .order_by(StripeWebhookEvent.received_at.desc())
            .limit(10)
        )
    ).all()
    diagnostic_rows = (
        await db.scalars(
            select(StripeBillingDiagnostic)
            .where(StripeBillingDiagnostic.group_id == group_id)
            .order_by(StripeBillingDiagnostic.created_at.desc())
            .limit(20)
        )
    ).all()

    stripe_price: StripePriceInfo | None = None
    dashboard_customer_url: str | None = None
    dashboard_subscription_url: str | None = None
    if subscription is not None and subscription.provider == SubscriptionProvider.stripe:
        stripe_config = await resolve_stripe_config(settings, db)
        is_test_mode = bool(
            stripe_config.secret_key and stripe_config.secret_key.startswith("sk_test_")
        )
        dashboard_root = (
            "https://dashboard.stripe.com/test" if is_test_mode else "https://dashboard.stripe.com"
        )
        if subscription.external_customer_id:
            dashboard_customer_url = (
                f"{dashboard_root}/customers/{subscription.external_customer_id}"
            )
        if subscription.external_subscription_id:
            dashboard_subscription_url = (
                f"{dashboard_root}/subscriptions/{subscription.external_subscription_id}"
            )
        if stripe_config.configured and stripe_config.secret_key and subscription.external_price_id:
            price_option = await fetch_price_amount(
                stripe_config.secret_key, subscription.external_price_id
            )
            if price_option is not None:
                stripe_price = StripePriceInfo(
                    currency=price_option.currency,
                    unit_amount=price_option.unit_amount,
                    formatted_amount=price_option.formatted_amount,
                )

    return SubscriptionDetailResponse(
        id=group.id,
        name=group.name,
        created_at=group.created_at,
        member_count=member_count,
        administrators=[
            HomeAdministratorSummary(user_id=row.id, display_name=row.display_name, email=row.email)
            for row in admin_rows
        ],
        subscription=await _subscription_response(db, subscription),
        entitlements=EntitlementsResponse(
            plan=definition.plan, booleans=definition.booleans, limits=definition.limits
        ),
        calendar_usage=await calendar_usage(db, group_id),
        member_usage=await member_usage(db, group_id),
        personal_routines_total=await personal_routines_total(db, group_id),
        recent_webhook_events=[
            WebhookEventSummary(
                id=row.id,
                stripe_event_id=row.stripe_event_id,
                event_type=row.event_type,
                received_at=row.received_at,
                outcome=row.outcome,
            )
            for row in webhook_rows
        ],
        billing_diagnostics=[
            StripeBillingDiagnosticResponse(
                id=row.id,
                created_at=row.created_at,
                source=row.source,
                stripe_mode=row.stripe_mode,
                stage=row.stage,
                result=row.result,
                stripe_event_id=row.stripe_event_id,
                checkout_session_id=row.checkout_session_id,
                stripe_customer_id=row.stripe_customer_id,
                stripe_subscription_id=row.stripe_subscription_id,
                group_id=row.group_id,
                stripe_subscription_status=row.stripe_subscription_status,
                stored_subscription_status=row.stored_subscription_status,
                stored_plan=row.stored_plan,
                effective_plan=row.effective_plan,
                safe_error_code=row.safe_error_code,
                safe_error_message=row.safe_error_message,
            )
            for row in diagnostic_rows
        ],
        history=[
            SubscriptionEventResponse(
                id=event.id,
                created_at=event.created_at,
                event_type=event.event_type,
                from_plan=event.from_plan,
                to_plan=event.to_plan,
                from_provider=event.from_provider,
                to_provider=event.to_provider,
                from_status=event.from_status,
                to_status=event.to_status,
                actor_administrator_id=event.actor_administrator_id,
                actor_display_name=actor_names.get(event.actor_administrator_id)
                if event.actor_administrator_id
                else None,
                reason=event.reason,
            )
            for event in history_rows
        ],
        stripe_price=stripe_price,
        stripe_dashboard_customer_url=dashboard_customer_url,
        stripe_dashboard_subscription_url=dashboard_subscription_url,
    )


@router.post(
    "/homes/{group_id}/subscription/reconcile-stripe", response_model=HomeSubscriptionResponse
)
async def reconcile_stripe_subscription(
    group_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HomeSubscriptionResponse:
    """Support/operations action: re-fetches this Home's Stripe Subscription
    directly from Stripe and re-applies it through the exact same normalized
    transition logic the webhook handler uses — never a manual field editor.
    See "Reconciliation / repair" in docs/architecture/commercial-entitlements.md."""
    require_recent_auth(context, settings)
    if await db.get(Group, group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    stripe_config = await resolve_stripe_config(settings, db)
    if not stripe_config.configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Billing is not available.")
    subscription_before = await get_home_subscription(db, group_id)
    previous = (
        {
            "plan": subscription_before.plan.value,
            "provider": subscription_before.provider.value,
            "status": subscription_before.status.value,
        }
        if subscription_before
        else None
    )
    try:
        await reconcile_home_subscription(
            db, stripe_config, group_id, actor_administrator_id=context.administrator.id
        )
    except NoStripeSubscriptionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ReconciliationValidationError as exc:
        await db.rollback()
        await log.awarning(
            "stripe_reconciliation_validation_failed",
            group_id=str(group_id),
            reason=str(exc),
        )
        await record_billing_diagnostic(
            db,
            source="manual_reconciliation",
            stage="validation",
            result="failed",
            stripe_mode=stripe_config.mode,
            group_id=group_id,
            safe_error_code="reconciliation_validation_failed",
            safe_error_message="Stripe state failed reconciliation validation.",
        )
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except SubscriptionOwnershipMismatchError as exc:
        # Never silently attach another Home's Stripe object — surface this
        # as a support/security exception for an operator to investigate,
        # not a normal reconciliation outcome.
        await db.rollback()
        await log.aerror(
            "stripe_reconciliation_ownership_mismatch", group_id=str(group_id), detail=str(exc)
        )
        await record_billing_diagnostic(
            db,
            source="manual_reconciliation",
            stage="validation",
            result="failed",
            stripe_mode=stripe_config.mode,
            group_id=group_id,
            safe_error_code="ownership_mismatch",
            safe_error_message="Stripe ownership did not match the Home.",
        )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This Home's Stripe subscription reference does not match Stripe's own record. "
            "Contact engineering before retrying.",
        ) from exc
    except (StripeUnavailableError, StripeRequestError) as exc:
        await log.aerror("stripe_reconciliation_error", group_id=str(group_id), detail=str(exc))
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Billing is not available."
        ) from exc
    subscription_after = await get_home_subscription(db, group_id)
    platform_audit(
        db,
        request,
        context,
        "home.subscription_reconciled",
        "home",
        group_id,
        reason=body.reason,
        previous=previous,
        new={
            "plan": subscription_after.plan.value,
            "provider": subscription_after.provider.value,
            "status": subscription_after.status.value,
        }
        if subscription_after
        else None,
    )
    await db.commit()
    db.expire_all()
    subscription_after = await get_home_subscription(db, group_id)
    await record_billing_diagnostic(
        db,
        source="manual_reconciliation",
        stage="completed",
        result=(
            "mismatch"
            if subscription_after
            and subscription_after.status.value in {"active", "trialing"}
            and resolve_effective_plan(subscription_after).value != "family"
            else "completed"
        ),
        stripe_mode=stripe_config.mode,
        stripe_customer_id=(
            subscription_after.external_customer_id if subscription_after else None
        ),
        stripe_subscription_id=(
            subscription_after.external_subscription_id if subscription_after else None
        ),
        group_id=group_id,
        stripe_subscription_status=subscription_after.status.value if subscription_after else None,
        safe_error_code=(
            "entitlement_mismatch"
            if subscription_after
            and subscription_after.status.value in {"active", "trialing"}
            and resolve_effective_plan(subscription_after).value != "family"
            else None
        ),
        safe_error_message=(
            "Stripe reports an active subscription but MyKhaya resolves Free."
            if subscription_after
            and subscription_after.status.value in {"active", "trialing"}
            and resolve_effective_plan(subscription_after).value != "family"
            else None
        ),
    )
    return await _subscription_response(db, subscription_after)


@router.post("/homes/{group_id}/notes", status_code=status.HTTP_201_CREATED)
async def add_home_note(
    group_id: uuid.UUID,
    body: NoteRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if await db.get(Group, group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    note = AdministrativeNote(
        administrator_id=context.administrator.id,
        target_type="home",
        target_id=group_id,
        body=body.body.strip(),
    )
    db.add(note)
    await db.flush()
    platform_audit(db, request, context, "home.note_added", "home", group_id)
    await db.commit()
    return {"id": note.id, "created_at": note.created_at}


@router.put("/homes/{group_id}/feature-flags/{key}")
async def update_home_feature_flag(
    group_id: uuid.UUID,
    key: FeatureKey,
    body: FeatureFlagUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    definition = module_definition(key.value)
    if definition.release_state == ReleaseState.hidden:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if not definition.home_override_allowed:
        # A per-person capability (e.g. app themes, ADR 0015) is controlled
        # only by its global switch; a Home override would be meaningless.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{definition.name} is controlled platform-wide and cannot be set per Home.",
        )
    if await db.get(Group, group_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    row = await db.scalar(
        select(FeatureOverride)
        .where(FeatureOverride.group_id == group_id, FeatureOverride.feature_key == key)
        .with_for_update()
    )
    previous = row.enabled if row else None
    if row is None:
        row = FeatureOverride(
            feature_key=key,
            group_id=group_id,
            enabled=body.enabled,
            updated_by=context.administrator.id,
        )
        db.add(row)
    else:
        row.enabled = body.enabled
        row.updated_by = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "feature_flag.home_override_updated",
        "home",
        group_id,
        reason=body.reason,
        previous={"key": key.value, "enabled": previous},
        new={"key": key.value, "enabled": body.enabled},
    )
    await db.commit()
    return {"key": key, "home_id": group_id, "enabled": body.enabled}


_HOME_DELETE_BLOCKER_MESSAGES = {
    "not_archived": "This Home must be Archived before it can be permanently deleted.",
    "has_active_members": "This Home still has active members.",
    "has_membership_history": (
        "This Home has been used by more than one member historically and cannot be "
        "permanently deleted."
    ),
    "has_calendar_events": "This Home has calendar events and cannot be permanently deleted.",
    "has_custom_labels": (
        "This Home has custom calendar categories and cannot be permanently deleted."
    ),
    "has_calendar_shares": (
        "This Home has external calendar shares and cannot be permanently deleted."
    ),
    "has_routines": "This Home has household routines and cannot be permanently deleted.",
    "has_reminders": "This Home has reminders and cannot be permanently deleted.",
    "has_meals": "This Home has meal plan data and cannot be permanently deleted.",
    "has_lists": "This Home has lists and cannot be permanently deleted.",
    "has_wishlists": "This Home has wishlist data and cannot be permanently deleted.",
    "has_invitations": "This Home has invitation history and cannot be permanently deleted.",
    "has_join_requests": "This Home has join-request history and cannot be permanently deleted.",
    "has_children": "This Home has managed child profiles and cannot be permanently deleted.",
    "has_active_subscription": (
        "This Home has a paid subscription and cannot be permanently deleted."
    ),
    "has_billing_history": "This Home has billing history and cannot be permanently deleted.",
    "is_managed_demo_home": (
        "This Home is a managed demo/test Home — use the Demo & Test Homes tool to delete "
        "it instead."
    ),
}


async def _home_delete_blockers(db: AsyncSession, group: Group) -> list[str]:
    """Slice 5B §13-17 — every reason permanent_delete_home would refuse,
    computed up front so both the mutation and the read-only eligibility
    preflight report the same set. "Meaningful content" (§14) is defined as
    any row at all in any of these tables — the only rows a genuinely
    untouched Home is allowed to have are the ones create_group itself
    always creates (the creator's own Membership, the 2 scaffold
    HomeCalendars, the 7 system CalendarEventLabel rows, the Free
    HomeSubscription and its "created" HomeSubscriptionEvent) — none of
    which this function checks, by design, since none of them indicate the
    Home was ever actually used."""
    blockers: list[str] = []
    if group.archived_at is None:
        blockers.append("not_archived")

    active_membership_count = (
        await db.scalar(
            select(func.count(Membership.id)).where(
                Membership.group_id == group.id, Membership.removed_at.is_(None)
            )
        )
        or 0
    )
    if active_membership_count > 0:
        blockers.append("has_active_members")

    # §15: at most one Membership row, ever (the creator's own scaffold
    # row) — a second row, active or historical, means a real second
    # person was genuinely a member at some point.
    total_membership_count = (
        await db.scalar(select(func.count(Membership.id)).where(Membership.group_id == group.id))
        or 0
    )
    if total_membership_count > 1:
        blockers.append("has_membership_history")

    if await db.scalar(select(CalendarEvent.id).where(CalendarEvent.group_id == group.id).limit(1)):
        blockers.append("has_calendar_events")
    # is_system=True labels are the 7 seeded on every Home creation — only
    # an operator/household-created label indicates real use.
    if await db.scalar(
        select(CalendarEventLabel.id)
        .where(CalendarEventLabel.group_id == group.id, CalendarEventLabel.is_system.is_(False))
        .limit(1)
    ):
        blockers.append("has_custom_labels")
    if await db.scalar(
        select(CalendarShare.id).where(CalendarShare.source_group_id == group.id).limit(1)
    ):
        blockers.append("has_calendar_shares")
    if await db.scalar(
        select(HouseholdRoutine.id).where(HouseholdRoutine.group_id == group.id).limit(1)
    ):
        blockers.append("has_routines")
    if await db.scalar(select(Reminder.id).where(Reminder.group_id == group.id).limit(1)):
        blockers.append("has_reminders")
    if await db.scalar(
        select(Meal.id).where(Meal.group_id == group.id).limit(1)
    ) or await db.scalar(
        select(MealPlanEntry.id).where(MealPlanEntry.group_id == group.id).limit(1)
    ):
        blockers.append("has_meals")
    if await db.scalar(select(HouseholdList.id).where(HouseholdList.group_id == group.id).limit(1)):
        blockers.append("has_lists")
    if await db.scalar(select(Wishlist.id).where(Wishlist.home_id == group.id).limit(1)):
        blockers.append("has_wishlists")
    if await db.scalar(select(Invitation.id).where(Invitation.group_id == group.id).limit(1)):
        blockers.append("has_invitations")
    if await db.scalar(
        select(HomeJoinRequest.id).where(HomeJoinRequest.group_id == group.id).limit(1)
    ):
        blockers.append("has_join_requests")
    if await db.scalar(select(ChildProfile.id).where(ChildProfile.group_id == group.id).limit(1)):
        blockers.append("has_children")

    subscription = await get_home_subscription(db, group.id)
    if subscription is not None and subscription.plan != SubscriptionPlan.free:
        blockers.append("has_active_subscription")
    # §16: any HISTORICAL non-free billing event blocks too, not just the
    # current plan — protects local billing/audit history from the
    # HomeSubscriptionEvent CASCADE a Group delete would otherwise trigger.
    if await db.scalar(
        select(HomeSubscriptionEvent.id)
        .where(
            HomeSubscriptionEvent.group_id == group.id,
            HomeSubscriptionEvent.to_plan != SubscriptionPlan.free,
        )
        .limit(1)
    ):
        blockers.append("has_billing_history")

    if await db.scalar(
        select(ManagedDemoHome.id).where(ManagedDemoHome.home_id == group.id).limit(1)
    ):
        blockers.append("is_managed_demo_home")

    return blockers


@router.get(
    "/homes/{group_id}/permanent-delete/eligibility",
    response_model=HomeDeleteEligibilityResponse,
)
async def home_delete_eligibility(
    group_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> HomeDeleteEligibilityResponse:
    group = await db.get(Group, group_id)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    blockers = await _home_delete_blockers(db, group)
    return HomeDeleteEligibilityResponse(eligible=not blockers, blockers=blockers)


@router.post("/homes/{group_id}/permanent-delete")
async def permanent_delete_home(
    group_id: uuid.UUID,
    body: PermanentDeleteHomeRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """PCC "Permanently delete Home" (Slice 5B). Only ever reachable for a
    genuinely empty, disposable Archived Home — see _home_delete_blockers.
    Registered before home_state's `/homes/{group_id}/{action}` catch-all
    so this more specific path is matched first (FastAPI/Starlette resolve
    routes in registration order, not by specificity)."""
    require_recent_auth(context, settings)
    group = await db.get(Group, group_id, with_for_update=True)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")
    if body.confirmation_text != group.name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Confirmation text does not match this Home's current name.",
        )
    blockers = await _home_delete_blockers(db, group)
    if blockers:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            _HOME_DELETE_BLOCKER_MESSAGES.get(
                blockers[0], "This Home cannot be permanently deleted right now."
            ),
        )

    # Snapshot before deleting (Slice 5B §18 — Home-name retention is
    # permitted here, unlike User anonymisation's PII, since this is an
    # operational record of an administrative action, not the erasure of a
    # person's identity). AdministrativeAuditEvent.target_id has no FK
    # constraint, so this row survives the Group's deletion untouched.
    platform_audit(
        db,
        request,
        context,
        "home.permanently_deleted",
        "home",
        group.id,
        reason=body.reason,
        previous={"lifecycle": "archived", "name": group.name},
        new={"lifecycle": "deleted"},
        # Documented retention (docs/security/data-retention.md): this record
        # is the only surviving trace of a hard-deleted Home's identity.
        retain=frozenset({"name"}),
    )
    # A bulk statement, not `db.delete()` on loaded objects — Group.memberships
    # has no cascade="all, delete-orphan"/passive_deletes configured at the
    # ORM relationship level (only the DB-level FK is ondelete=CASCADE), so
    # letting SQLAlchemy manage this itself would try to NULL out group_id
    # on the up-to-one allowed historical Membership row (§15) before
    # deleting the Group, which fails outright since group_id is NOT NULL.
    # Deleting it explicitly first sidesteps the ORM relationship entirely;
    # every other CASCADE (calendars, events, subscription, etc. — none of
    # which _home_delete_blockers permits to have any rows anyway) is left
    # to the database itself.
    await db.execute(delete(Membership).where(Membership.group_id == group.id))
    await db.delete(group)
    await db.commit()
    return {"message": "Home permanently deleted."}


@router.post("/homes/{group_id}/{action}")
async def home_state(
    group_id: uuid.UUID,
    action: Literal["suspend", "reactivate", "archive", "restore"],
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """suspend/reactivate are Disabled-state transitions; archive/restore are
    the separate Archived-state ones (migration 0053_lifecycle_archived_
    state) — kept on this one dynamic-action endpoint rather than splitting
    into new routes, matching how this endpoint already owned suspend and
    reactivate together."""
    require_recent_auth(context, settings)
    group = await db.get(Group, group_id, with_for_update=True)
    if group is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That Home could not be found.")

    if action in ("suspend", "reactivate"):
        if action == "suspend":
            try:
                previous_lifecycle = _apply_home_disable(group)
            except LifecycleActionError as error:
                raise HTTPException(status.HTTP_409_CONFLICT, error.message) from error
            previous = previous_lifecycle == "active"
        else:
            if group.archived_at is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "This Home is archived. Restore the Home instead."
                )
            previous = group.is_active
            group.is_active = True
            group.suspended_at = None
        platform_audit(
            db,
            request,
            context,
            f"home.{action}d" if action == "suspend" else "home.reactivated",
            "home",
            group.id,
            reason=body.reason,
            previous={"active": previous},
            new={"active": group.is_active},
        )
        await db.commit()
        return {"message": f"Home {action}d." if action == "suspend" else "Home reactivated."}

    if action == "archive":
        # Only this Home's own row changes — member User accounts are never
        # touched, so users belonging to other active Homes keep working
        # normally (item 6 of the Slice 3 spec).
        previous_lifecycle = _apply_home_archive(group)
        assert group.archived_at is not None  # _apply_home_archive always sets it
        now = group.archived_at
        platform_audit(
            db,
            request,
            context,
            "home.archived",
            "home",
            group.id,
            reason=body.reason,
            previous={"lifecycle": previous_lifecycle},
            new={"lifecycle": "archived", "archived_at": now.isoformat()},
        )
        await db.commit()
        return {"message": "Home archived."}

    # action == "restore"
    if group.archived_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This Home is not archived.")
    # Section 7: validate a Home Admin still exists before restoring to
    # normal use — a Home archived while its sole admin was later moved out
    # (Slice 2) or otherwise removed must not silently come back with no one
    # able to manage it. No billing-policy invention: HomeSubscription state
    # isn't blocked here since Slice 2 established billing_owner_user_id is
    # informational-only and never a gate on Home usability.
    if await home_admin_count(db, group_id) < 1:
        active_member_count = (
            await db.scalar(
                select(func.count(Membership.id)).where(
                    Membership.group_id == group_id, Membership.removed_at.is_(None)
                )
            )
            or 0
        )
        if active_member_count > 0:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This Home has no Home Admin. Assign one before restoring it.",
            )
    group.is_active = True
    group.suspended_at = None
    group.archived_at = None
    platform_audit(
        db,
        request,
        context,
        "home.restored",
        "home",
        group.id,
        reason=body.reason,
        previous={"lifecycle": "archived"},
        new={"lifecycle": "active"},
    )
    await db.commit()
    return {"message": "Home restored to Active."}


@router.post("/homes/bulk-lifecycle", response_model=BulkLifecycleResponse)
async def bulk_home_lifecycle(
    body: BulkLifecycleRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BulkLifecycleResponse:
    """PCC → Account & Home Cleanup (Slice 4) — bulk Disable/Archive for
    Homes. Same _apply_home_disable/_apply_home_archive transitions
    home_state's suspend/archive actions use, once per target, each in its
    own commit. Member User accounts are never touched — only each Home's
    own row changes."""
    require_recent_auth(context, settings)
    batch_id = uuid.uuid4()
    succeeded: list[uuid.UUID] = []
    failed: list[BulkLifecycleFailure] = []
    seen: set[uuid.UUID] = set()
    for group_id in body.ids:
        if group_id in seen:
            continue
        seen.add(group_id)
        group = await db.get(Group, group_id, with_for_update=True)
        if group is None:
            failed.append(
                BulkLifecycleFailure(
                    id=group_id, code="not_found", message="That Home could not be found."
                )
            )
            continue
        try:
            if body.action == "disable":
                previous_lifecycle = _apply_home_disable(group)
                new_lifecycle, audit_action = "disabled", "home.suspended"
            else:
                previous_lifecycle = _apply_home_archive(group)
                new_lifecycle, audit_action = "archived", "home.archived"
        except LifecycleActionError as error:
            # See the equivalent comment in bulk_user_lifecycle — no
            # rollback needed (nothing was mutated), and rolling back here
            # would expire context.administrator for the rest of the loop.
            failed.append(BulkLifecycleFailure(id=group_id, code=error.code, message=error.message))
            continue
        platform_audit(
            db,
            request,
            context,
            audit_action,
            "home",
            group.id,
            reason=body.reason,
            previous={"lifecycle": previous_lifecycle},
            new={"lifecycle": new_lifecycle, "batch_id": str(batch_id)},
        )
        await db.commit()
        succeeded.append(group_id)
    return BulkLifecycleResponse(succeeded=succeeded, failed=failed)


_NATIVE_PUSH_HEALTH_BUCKETS = ("production_apns", "sandbox_apns", "android_fcm", "legacy_ios")


def _native_push_health_bucket(platform: str, apns_environment: str | None) -> str:
    """Same classification already used by the PCC push summary's
    native_registrations_by_environment, applied here to delivery rows
    instead of device counts. Android has no APNs-environment concept at
    all (always NULL) so platform is checked first; "legacy_ios" is a
    pre-migration-0075 iOS row awaiting natural promotion on its own next
    re-registration, not a production-provider failure — see the PCC Push
    Health audit's classification findings. Never inferred from server
    hostname/deployment environment — only the device's own stored,
    entitlement-derived apns_environment."""
    if platform == "android":
        return "android_fcm"
    if apns_environment == "production":
        return "production_apns"
    if apns_environment == "sandbox":
        return "sandbox_apns"
    return "legacy_ios"


async def _native_push_health_components(
    db: AsyncSession, window_start: datetime
) -> dict[str, dict[str, int]]:
    """Per-component success/failure/distinct-failing-device counts within
    the given window. Failed rows are excluded when their device is
    *currently* disabled: a stale/rejected registration's already-logged
    failures should not keep Health looking unhealthy once it can no
    longer generate new ones (disabled devices are already excluded from
    the engine's own fan-out) — a read-time interpretation only, no
    historical NotificationDelivery row is altered. See the native-push-
    device-lifecycle audit's "Device-lifecycle interaction" finding."""
    components: dict[str, dict[str, int]] = {
        bucket: {"successes": 0, "failures": 0, "failing_devices": 0}
        for bucket in _NATIVE_PUSH_HEALTH_BUCKETS
    }
    success_rows = await db.execute(
        select(NativePushDevice.platform, NativePushDevice.apns_environment, func.count())
        .select_from(NotificationDelivery)
        .join(NativePushDevice, NativePushDevice.id == NotificationDelivery.native_push_device_id)
        .where(
            NotificationDelivery.status == NotificationDeliveryStatus.sent,
            NotificationDelivery.attempted_at > window_start,
        )
        .group_by(NativePushDevice.platform, NativePushDevice.apns_environment)
    )
    for platform, apns_environment, count in success_rows.all():
        components[_native_push_health_bucket(platform, apns_environment)]["successes"] += count

    failure_rows = await db.execute(
        select(
            NativePushDevice.platform,
            NativePushDevice.apns_environment,
            func.count(),
            func.count(func.distinct(NotificationDelivery.native_push_device_id)),
        )
        .select_from(NotificationDelivery)
        .join(NativePushDevice, NativePushDevice.id == NotificationDelivery.native_push_device_id)
        .where(
            NotificationDelivery.status == NotificationDeliveryStatus.failed,
            NotificationDelivery.attempted_at > window_start,
            NativePushDevice.disabled_at.is_(None),
        )
        .group_by(NativePushDevice.platform, NativePushDevice.apns_environment)
    )
    for platform, apns_environment, count, failing_devices in failure_rows.all():
        bucket = components[_native_push_health_bucket(platform, apns_environment)]
        bucket["failures"] += count
        bucket["failing_devices"] += failing_devices

    return components


async def _web_push_health_component(db: AsyncSession, window_start: datetime) -> dict[str, int]:
    """Mirrors _native_push_health_components' shape for the one channel
    that isn't a NativePushDevice at all — a PushSubscription (browser)
    row. No disabled-row exclusion is needed here: this phase's exclusion
    rule is specific to native registrations (see that function's own
    docstring); Web Push subscriptions were not part of the audited
    device-lifecycle interaction and this phase does not extend it."""
    successes = (
        await db.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.push_subscription_id.is_not(None),
                NotificationDelivery.status == NotificationDeliveryStatus.sent,
                NotificationDelivery.attempted_at > window_start,
            )
        )
        or 0
    )
    failures = (
        await db.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.push_subscription_id.is_not(None),
                NotificationDelivery.status == NotificationDeliveryStatus.failed,
                NotificationDelivery.attempted_at > window_start,
            )
        )
        or 0
    )
    failing_subscriptions = (
        await db.scalar(
            select(func.count(func.distinct(NotificationDelivery.push_subscription_id))).where(
                NotificationDelivery.push_subscription_id.is_not(None),
                NotificationDelivery.status == NotificationDeliveryStatus.failed,
                NotificationDelivery.attempted_at > window_start,
            )
        )
        or 0
    )
    return {"successes": successes, "failures": failures, "failing_devices": failing_subscriptions}


def _probe_file_storage(storage_dir: Path) -> shutil._ntuple_diskusage:
    """Blocking on purpose — run via asyncio.to_thread. A real write/read/delete
    probe (not just checking the path exists) confirms the volume is actually
    usable, not just present. Isolated to a single small dedicated file, never a
    destructive operation on anything an avatar upload might have written."""
    storage_dir.mkdir(parents=True, exist_ok=True)
    probe_path = storage_dir / f".health-check-{uuid.uuid4().hex}"
    probe_path.write_bytes(b"ok")
    probe_path.read_bytes()
    probe_path.unlink()
    return shutil.disk_usage(storage_dir)


# PCC Health's own vocabulary (it deliberately never shows an "Unknown"
# placeholder): a component without a fresh observation is "not verified",
# which makes the card a Warning rather than Healthy.
_MONITOR_STATE_WORDS = {
    "healthy": "healthy",
    "degraded": "degraded",
    "unavailable": "unavailable",
    "unknown": "not verified",
}


async def _external_dependencies_card(db: AsyncSession, now: datetime) -> dict[str, Any]:
    runner_fresh = await runner_is_fresh(db, now)
    rows = (await db.scalars(select(MonitorComponent))).all()
    external: list[tuple[str, str, MonitorComponent]] = []
    for row in rows:
        definition = MONITOR_CATALOGUE.get(row.key)
        if definition is None or definition.category != "external":
            continue
        state = monitor_effective_state(row, now, runner_fresh=runner_fresh)
        if state in ("not_applicable", "disabled"):
            continue
        external.append((definition.name, state, row))
    if not rows:
        return {
            "state": "Not configured",
            "explanation": "Automated monitoring has not recorded any observations yet.",
            "last_success": None,
            "last_failure": None,
            "action": "Confirm the scheduler is running; see Automated monitoring below.",
        }
    if not external:
        return {
            "state": "Not applicable",
            "explanation": "No external provider integration is enabled in this environment.",
            "last_success": None,
            "last_failure": None,
            "action": None,
        }
    states = {state for _, state, _ in external}
    if "unavailable" in states:
        worst = "Unavailable"
    elif "degraded" in states:
        worst = "Degraded"
    elif states - {"healthy"}:
        worst = "Warning"
    else:
        worst = "Healthy"
    problems = [
        f"{name} ({_MONITOR_STATE_WORDS.get(state, state)})"
        for name, state, _ in external
        if state != "healthy"
    ]
    return {
        "state": worst,
        "explanation": (
            f"{len(external)} monitored provider checks. "
            + (
                "Needing attention: " + ", ".join(problems) + "."
                if problems
                else "All are currently healthy."
            )
        ),
        "last_success": max(
            (row.last_success_at for _, _, row in external if row.last_success_at), default=None
        ),
        "last_failure": max(
            (row.last_failure_at for _, _, row in external if row.last_failure_at), default=None
        ),
        "action": "Review Automated monitoring below." if problems else None,
    }


@router.get("/health")
async def internal_health(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    checked = datetime.now(UTC)
    services: list[dict[str, Any]] = []

    def observation(
        service: str,
        state: str,
        explanation: str,
        *,
        last_success: datetime | None = None,
        last_failure: datetime | None = None,
        action: str | None = None,
        components: list[dict[str, Any]] | None = None,
    ) -> None:
        row: dict[str, Any] = {
            "service": service,
            "state": state,
            "explanation": explanation,
            "last_checked": checked,
            "last_success": last_success,
            "last_failure": last_failure,
            "recommended_action": action,
        }
        # Additive/optional — every other card omits this key entirely, so
        # existing consumers (PCC Health page's flat table, other tests) see
        # no shape change. Only "Push notifications" currently populates it,
        # to break an otherwise undifferentiated pass/fail verdict into its
        # real components (production APNs / sandbox APNs / Android FCM /
        # Web Push / legacy iOS) — see the PCC Push Health audit.
        if components is not None:
            row["components"] = components
        services.append(row)

    observation(
        "Application process",
        "Healthy",
        "The authenticated diagnostics request completed.",
        last_success=checked,
    )
    try:
        await db.execute(text("SELECT 1"))
        observation(
            "Database",
            "Healthy",
            "Database connectivity check succeeded.",
            last_success=checked,
        )
    except Exception as exc:
        await log.awarning(
            "platform_health_check_failed", service="database", error=type(exc).__name__
        )
        observation(
            "Database",
            "Unavailable",
            "Database connectivity check failed.",
            last_failure=checked,
            action="Check the database service and deployment credentials.",
        )

    try:
        revision = await db.scalar(text("SELECT version_num FROM alembic_version"))
        config_path = next(
            (
                candidate
                for candidate in (Path.cwd() / "alembic.ini", Path.cwd() / "apps/api/alembic.ini")
                if candidate.exists()
            ),
            None,
        )
        expected_heads: set[str] | None = None
        if config_path:
            alembic_config = AlembicConfig(str(config_path))
            alembic_config.set_main_option(
                "script_location", str(config_path.parent / "migrations")
            )
            expected_heads = set(ScriptDirectory.from_config(alembic_config).get_heads())
        migration_current = bool(revision and expected_heads and revision in expected_heads)
        observation(
            "Migration state",
            "Healthy"
            if migration_current
            else ("Not configured" if expected_heads is None else "Warning"),
            "The database schema is at the current migration head."
            if migration_current
            else (
                "Migration scripts are not available in this diagnostics runtime."
                if expected_heads is None
                else "The database schema is not at the current migration head."
            ),
            last_success=checked if migration_current else None,
            action=None
            if migration_current
            else (
                "Include migration scripts in the runtime diagnostics image."
                if expected_heads is None
                else "Run the deployment migration step before serving traffic."
            ),
        )
    except Exception as exc:
        await log.awarning(
            "platform_health_check_failed", service="migrations", error=type(exc).__name__
        )
        observation(
            "Migration state",
            "Unavailable",
            "The applied database migration revision could not be read.",
            last_failure=checked,
            action="Verify the Alembic migration table and deployment migration step.",
        )

    redis = Redis.from_url(settings.redis_url, socket_timeout=2, decode_responses=True)
    try:
        await redis.ping()
        queued = int(await redis.llen("mykhaya:jobs"))
        observation(
            "Cache",
            "Healthy",
            "Redis responded to the live connectivity check.",
            last_success=checked,
        )
        observation(
            "Queue",
            "Healthy",
            f"The live queue contains {queued} job{'s' if queued != 1 else ''}.",
            last_success=checked,
        )
    except Exception as exc:
        await log.awarning(
            "platform_health_check_failed", service="redis", error=type(exc).__name__
        )
        observation(
            "Cache",
            "Unavailable",
            "Redis did not respond to the live connectivity check.",
            last_failure=checked,
            action="Check the Redis service and network path.",
        )
        observation(
            "Queue",
            "Unavailable",
            "Live queue depth could not be retrieved.",
            last_failure=checked,
            action="Restore Redis connectivity before retrying jobs.",
        )
    finally:
        await redis.aclose()

    heartbeats = (await db.scalars(select(OperationalHeartbeat))).all()
    by_service = {row.service: row for row in heartbeats}
    for name in ("worker", "scheduler"):
        row = by_service.get(name)
        stale = row is None or (checked - row.observed_at).total_seconds() > 30
        observation(
            name.title(),
            "Unavailable" if row is None else ("Degraded" if stale else "Healthy"),
            "No heartbeat has been recorded."
            if row is None
            else ("The last heartbeat is stale." if stale else "The heartbeat is current."),
            last_success=row.last_success_at if row else None,
            action=f"Check the {name} service process." if stale else None,
        )

    # NotificationDelivery (not WorkerJobRecord) is authoritative for channel
    # health — it's the per-recipient outcome record already used by the
    # Communications Timeline/Diagnostics pages, so this card can never disagree
    # with those. WorkerJobRecord remains the source for the Jobs page, which is
    # about job execution, not delivery outcome.
    last_email_success = await db.scalar(
        select(func.max(NotificationDelivery.attempted_at)).where(
            NotificationDelivery.channel == NotificationChannel.email,
            NotificationDelivery.status == NotificationDeliveryStatus.sent,
        )
    )
    last_email_failure = await db.scalar(
        select(func.max(NotificationDelivery.attempted_at)).where(
            NotificationDelivery.channel == NotificationChannel.email,
            NotificationDelivery.status == NotificationDeliveryStatus.failed,
        )
    )
    recent_email_failures = (
        await db.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.channel == NotificationChannel.email,
                NotificationDelivery.status == NotificationDeliveryStatus.failed,
                NotificationDelivery.attempted_at > checked - timedelta(hours=24),
            )
        )
        or 0
    )
    email_config = await resolve_smtp_config(settings, db)
    email_configured = email_config.configured
    observation(
        "Email",
        "Not configured"
        if not email_configured
        else ("Degraded" if recent_email_failures > 0 else "Healthy"),
        "No email transport is configured."
        if not email_configured
        else (
            f"{recent_email_failures} delivery failure"
            f"{'s' if recent_email_failures != 1 else ''} in the last 24 hours. See the Email page."
            if recent_email_failures
            else "The email transport is configured and recent deliveries have succeeded."
        ),
        last_success=last_email_success,
        last_failure=last_email_failure,
        action=None if email_configured else "Configure the deployment email transport.",
    )

    # Push notifications — see docs/architecture/notification-engine.md and
    # the PCC Push Health audit this replaces. Deliberately computed as
    # separate components rather than one undifferentiated pass/fail count:
    # a single stale sandbox/Xcode registration must never read the same as
    # a real production-provider outage (Web Push, production APNs, and FCM
    # are the "production-relevant" set below; sandbox APNs and legacy iOS
    # are surfaced but never alone degrade the top-level state).
    push_config = await resolve_push_config(settings, db)
    apns_config = resolve_apns_config(settings)
    fcm_configured = fcm_indicated(settings)
    any_push_provider_configured = (
        push_config.configured or apns_config.configured or fcm_configured
    )
    active_subscriptions = (
        await db.scalar(
            select(func.count())
            .select_from(PushSubscription)
            .where(PushSubscription.disabled_at.is_(None))
        )
        or 0
    )
    # Unwindowed all-time max, unchanged from before this phase — still
    # mixes every channel, kept only as a coarse "has this ever worked /
    # ever failed at all" timestamp pair; the per-component counts below are
    # what now drives the actual verdict.
    last_push_success = await db.scalar(
        select(func.max(NotificationDelivery.attempted_at)).where(
            NotificationDelivery.channel == NotificationChannel.push,
            NotificationDelivery.status == NotificationDeliveryStatus.sent,
        )
    )
    last_push_failure = await db.scalar(
        select(func.max(NotificationDelivery.attempted_at)).where(
            NotificationDelivery.channel == NotificationChannel.push,
            NotificationDelivery.status == NotificationDeliveryStatus.failed,
        )
    )

    push_window_start = checked - timedelta(hours=24)
    native_push_components = await _native_push_health_components(db, push_window_start)
    web_push_component = await _web_push_health_component(db, push_window_start)

    def push_component_state(bucket_key: str, failures: int) -> str:
        if failures == 0:
            return "Healthy"
        # Legacy iOS rows are pre-migration registrations awaiting natural
        # promotion, not a production-provider failure — "Warning" says so
        # without hiding that failures exist. Every other bucket (including
        # sandbox, which still must not degrade the *top-level* card) uses
        # "Degraded" for a genuine, visible failure at the component level.
        return "Warning" if bucket_key == "legacy_ios" else "Degraded"

    push_component_definitions = [
        ("Production APNs", "production_apns", native_push_components["production_apns"]),
        ("Sandbox APNs", "sandbox_apns", native_push_components["sandbox_apns"]),
        ("Android FCM", "android_fcm", native_push_components["android_fcm"]),
        ("Web Push", "web_push", web_push_component),
        ("Legacy iOS", "legacy_ios", native_push_components["legacy_ios"]),
    ]
    push_components_payload = [
        {
            "name": name,
            "state": push_component_state(key, data["failures"]),
            "successes_24h": data["successes"],
            "failures_24h": data["failures"],
            "failing_devices": data["failing_devices"],
        }
        for name, key, data in push_component_definitions
    ]

    # The only three components allowed to degrade the top-level card —
    # sandbox APNs and legacy iOS are deliberately excluded from this set.
    production_relevant_keys = {"production_apns", "android_fcm", "web_push"}
    failing_production_components = [
        name
        for name, key, data in push_component_definitions
        if key in production_relevant_keys and data["failures"] > 0
    ]
    non_production_issues = [
        name
        for name, key, data in push_component_definitions
        if key not in production_relevant_keys and data["failures"] > 0
    ]

    if not any_push_provider_configured:
        push_state = "Not configured"
        push_explanation = "No push provider is configured."
        push_action = "Configure a push provider on the Push page."
    elif failing_production_components:
        push_state = "Degraded"
        push_explanation = (
            f"{', '.join(failing_production_components)} "
            f"{'is' if len(failing_production_components) == 1 else 'are'} failing "
            "in the last 24 hours. See the Push page for details."
        )
        push_action = "Review the failing component(s) on the Push page."
    else:
        push_state = "Healthy"
        push_explanation = (
            f"{active_subscriptions} active web subscription"
            f"{'s' if active_subscriptions != 1 else ''}. "
            "All production-relevant push components are healthy."
        )
        if non_production_issues:
            push_explanation += (
                f" {', '.join(non_production_issues)} "
                f"{'has' if len(non_production_issues) == 1 else 'have'} recent failures — "
                "visible in the components below, not a production outage."
            )
        push_action = None

    observation(
        "Push notifications",
        push_state,
        push_explanation,
        last_success=last_push_success,
        last_failure=last_push_failure,
        action=push_action,
        components=push_components_payload,
    )

    storage_dir = Path(settings.avatar_storage_dir)
    try:
        usage = await asyncio.to_thread(_probe_file_storage, storage_dir)
        free_ratio = usage.free / usage.total if usage.total else 0
        low_space = free_ratio < 0.1
        observation(
            "File storage",
            "Degraded" if low_space else "Healthy",
            f"{usage.free // (1024 * 1024)} MB free of {usage.total // (1024 * 1024)} MB "
            f"({free_ratio:.0%}) at {storage_dir}. A write/read/delete probe succeeded.",
            last_success=checked,
            action="The storage volume is running low on free space." if low_space else None,
        )
    except OSError as exc:
        await log.awarning(
            "platform_health_check_failed", service="file_storage", error=type(exc).__name__
        )
        observation(
            "File storage",
            "Unavailable",
            "The storage path could not be written to, read from, or deleted.",
            last_failure=checked,
            action="Check the storage volume mount and permissions.",
        )

    latest_backup = await db.scalar(
        select(BackupRun).order_by(BackupRun.started_at.desc()).limit(1)
    )
    if latest_backup is None:
        observation(
            "Backup service",
            "Not configured",
            "No backup run has ever been recorded.",
            action="Schedule infrastructure/scripts/backup.sh and confirm it reports completion.",
        )
    else:
        age_hours = (checked - latest_backup.started_at).total_seconds() / 3600
        overdue = age_hours > settings.backup_expected_interval_hours
        if not latest_backup.succeeded:
            observation(
                "Backup service",
                "Unavailable",
                f"The most recent backup attempt failed. {latest_backup.detail or ''}".strip(),
                last_failure=latest_backup.started_at,
                action="Check the backup job logs.",
            )
        else:
            size_note = (
                f", {latest_backup.size_bytes // (1024 * 1024)} MB"
                if latest_backup.size_bytes
                else ""
            )
            observation(
                "Backup service",
                "Degraded" if overdue else "Healthy",
                f"Last successful backup {age_hours:.1f}h ago{size_note}."
                + (" This is overdue." if overdue else ""),
                last_success=latest_backup.completed_at or latest_backup.started_at,
                action=(
                    "The latest backup is overdue — check the backup schedule." if overdue else None
                ),
            )

    # External providers (Stripe, DVSA, DVLA, Apple/Google sign-in, push
    # gateways) are monitored continuously by mykhaya.monitoring; this card is
    # a read-only summary of those persisted observations, never a second
    # live probe. Email (SMTP) keeps its own card above and is not repeated.
    external_card = await _external_dependencies_card(db, checked)
    observation(
        "External dependencies",
        external_card["state"],
        external_card["explanation"],
        last_success=external_card["last_success"],
        last_failure=external_card["last_failure"],
        action=external_card["action"],
    )
    observation(
        "Public status service",
        "Healthy" if settings.status_public_enabled else "Not configured",
        "The public status route is enabled in this application process."
        if settings.status_public_enabled
        else "The public status route is disabled.",
        last_success=checked if settings.status_public_enabled else None,
        action=None
        if settings.status_public_enabled
        else "Enable the public status service if required.",
    )
    overall = "Healthy"
    if any(row["state"] == "Unavailable" for row in services):
        overall = "Degraded"
    elif any(row["state"] == "Degraded" for row in services):
        overall = "Warning"
    return {"overall": overall, "services": services, "checked_at": checked}


@router.get("/jobs")
async def jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    total = await db.scalar(select(func.count(WorkerJobRecord.id))) or 0
    state_counts = (
        await db.execute(
            select(WorkerJobRecord.status, func.count(WorkerJobRecord.id)).group_by(
                WorkerJobRecord.status
            )
        )
    ).all()
    pending = (
        await db.scalar(
            select(func.count(OutboxEvent.id)).where(
                OutboxEvent.processed_at.is_(None), OutboxEvent.available_at <= now
            )
        )
        or 0
    )
    scheduled = (
        await db.scalar(
            select(func.count(OutboxEvent.id)).where(
                OutboxEvent.processed_at.is_(None), OutboxEvent.available_at > now
            )
        )
        or 0
    )
    redis_depth: int | None = None
    redis = Redis.from_url(settings.redis_url, socket_timeout=2, decode_responses=True)
    try:
        redis_depth = int(await redis.llen("mykhaya:jobs"))
    except Exception as exc:
        await log.awarning(
            "platform_metric_unavailable", metric="jobs_queue", error=type(exc).__name__
        )
    finally:
        await redis.aclose()
    worker_heartbeat = await db.get(OperationalHeartbeat, "worker")
    scheduler_heartbeat = await db.get(OperationalHeartbeat, "scheduler")
    next_scheduled_execution = await db.scalar(
        select(func.min(OutboxEvent.available_at)).where(OutboxEvent.processed_at.is_(None))
    )
    last_success = await db.scalar(
        select(func.max(WorkerJobRecord.finished_at)).where(WorkerJobRecord.status == "completed")
    )
    rows = (
        await db.scalars(
            select(WorkerJobRecord)
            .order_by(WorkerJobRecord.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    outbox_ids = [row.outbox_event_id for row in rows if row.outbox_event_id]
    outbox_rows = {
        event.id: event
        for event in (
            await db.scalars(select(OutboxEvent).where(OutboxEvent.id.in_(outbox_ids)))
        ).all()
    }
    return {
        "summary": {
            **{str(state): count for state, count in state_counts},
            "queued": None if redis_depth is None else redis_depth + pending,
            "scheduled": scheduled,
            "worker_heartbeat": worker_heartbeat.observed_at if worker_heartbeat else None,
            "scheduler_heartbeat": scheduler_heartbeat.observed_at if scheduler_heartbeat else None,
            "next_scheduled_execution": next_scheduled_execution,
            "last_successful_execution": last_success,
        },
        "items": [
            {
                "id": row.id,
                "job_type": row.topic,
                "state": row.status,
                "created_at": row.created_at,
                "started_at": row.started_at,
                "completed_at": row.finished_at,
                "duration_ms": (
                    int((row.finished_at - row.started_at).total_seconds() * 1000)
                    if row.finished_at and row.started_at
                    else None
                ),
                "retry_count": row.attempts,
                "safe_failure_message": row.error,
                "occurrence_id": outbox.dedupe_key if outbox else None,
                "scheduled_for": outbox.payload.get("date") if outbox else None,
            }
            for row in rows
            for outbox in [outbox_rows.get(row.outbox_event_id) if row.outbox_event_id else None]
        ],
        "page": page,
        "page_size": page_size,
        "total": total,
    }


@router.post("/jobs/{job_id}/retry")
async def retry_job(
    job_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    job = await db.get(WorkerJobRecord, job_id, with_for_update=True)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That job could not be found.")
    if job.status != "failed" or job.outbox_event_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only failed queued jobs can be retried.")
    event = await db.get(OutboxEvent, job.outbox_event_id)
    if event is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The source event is no longer available.")
    job.status = "queued"
    job.finished_at = None
    job.error = None
    platform_audit(
        db,
        request,
        context,
        "job.retry_requested",
        "job",
        job.id,
        reason=body.reason,
        previous={"status": "failed"},
        new={"status": "queued"},
    )
    await db.commit()
    redis = Redis.from_url(settings.redis_url, socket_timeout=2, decode_responses=True)
    try:
        await redis.rpush("mykhaya:jobs", json.dumps({"event_id": str(event.id)}))
    except Exception as exc:
        job.status = "failed"
        job.error = "QueueUnavailable"
        await db.commit()
        await log.awarning("job_retry_enqueue_failed", job_id=str(job.id), error=type(exc).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The queue is unavailable."
        ) from exc
    finally:
        await redis.aclose()
    return {"id": job.id, "state": "queued"}


@router.get("/settings")
async def settings_list(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    rows = {row.key: row for row in (await db.scalars(select(PlatformSetting))).all()}
    items = []
    for key, definition in SETTINGS_SCHEMA.items():
        if key in rows:
            value = rows[key].value.get("value")
            state = "configured"
        else:
            fallback = resolve_environment_fallback(key, settings)
            value = False if key == "home_migration_enabled" else fallback
            state = (
                "default" if fallback is not None or key == "home_migration_enabled" else "unset"
            )
        items.append(
            {
                "key": key,
                "label": definition.label,
                "description": definition.description,
                "section": definition.section,
                "value_type": definition.value_type,
                "risk": definition.risk,
                "runtime_effect": definition.runtime_effect,
                "consumer_visible": definition.consumer_visible,
                "editable": True,
                "value": value,
                "state": state,
            }
        )
    return {
        "settings": items,
        # Deployment label only (development/staging/production) for the PCC
        # Settings at-a-glance strip; never a secret.
        "deployment_environment": settings.environment,
        "environment": [
            {
                "key": "public_url",
                "value": settings.public_web_url,
                "category": "environment_controlled",
                "editable": False,
            },
            {
                "key": "admin_url",
                "value": settings.admin_url,
                "category": "environment_controlled",
                "editable": False,
            },
            {
                "key": "status_url",
                "value": settings.status_url,
                "category": "environment_controlled",
                "editable": False,
            },
        ],
    }


@router.get("/signup-state", response_model=SignupStateResponse)
async def platform_signup_state(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SignupStateResponse:
    """Return registration state to PCC without using the consumer surface."""
    return await resolve_signup_state(db, settings)


async def _syslog_row(db: AsyncSession) -> PlatformSetting | None:
    return await db.scalar(select(PlatformSetting).where(PlatformSetting.key == "central_syslog"))


@router.get("/logging/syslog")
async def syslog_settings(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    row = await _syslog_row(db)
    config = syslog_config_from_platform_value(row.value if row else {}, settings.environment)
    dispatcher = current_dispatcher()
    return {
        **config.public_dict(
            last_success=dispatcher.last_successful_delivery if dispatcher else None,
            last_error=dispatcher.last_error if dispatcher else None,
            dropped_count=dispatcher.dropped_count if dispatcher else 0,
        ),
        "allowed_networks": private_networks.policy(settings).public(),
    }


@router.get("/logging/syslog/diagnostics")
async def syslog_diagnostics(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
) -> dict[str, Any]:
    dispatcher = current_dispatcher()
    if dispatcher is None:
        return {
            "enabled": False,
            "dispatcher_running": False,
            "config_loaded": False,
            "queue_size": 0,
            "queue_capacity": 1000,
            "events_seen": 0,
            "events_queued": 0,
            "events_sent": 0,
            "events_filtered": 0,
            "events_category_filtered": 0,
            "events_dropped": 0,
            "transport_failures": 0,
            "last_dispatch_attempt": None,
            "last_successful_delivery": None,
            "last_error": None,
        }
    return dispatcher.diagnostics()


@router.put("/logging/syslog")
async def update_syslog_settings(
    body: SyslogSettingsUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SETTINGS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    value = body.model_dump(exclude={"reason", "confirmed"})
    config = SyslogConfig.from_value(value, settings.environment)
    network_policy = private_networks.policy(settings)
    if config.enabled and config.host:
        problem = await syslog_destination_problem(config, network_policy)
        if problem is not None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    row = await _syslog_row(db)
    previous = row.value.get("value") if row else {"enabled": False}
    if row is None:
        row = PlatformSetting(
            key="central_syslog", value={"value": value}, updated_by=context.administrator.id
        )
        db.add(row)
    else:
        row.value = {"value": value}
        row.updated_by = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "central_logging.syslog_settings_changed",
        "platform_setting",
        reason=body.reason,
        previous=previous,
        new=config.public_dict(),
    )
    await db.commit()
    return {**config.public_dict(), "allowed_networks": network_policy.public()}


@router.post("/logging/syslog/test")
async def test_syslog_settings(
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    require_recent_auth(context, settings)
    row = await _syslog_row(db)
    config = syslog_config_from_platform_value(row.value if row else {}, settings.environment)
    if not config.enabled or not config.host:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Remote syslog is not enabled and configured."
        )
    dispatcher = current_dispatcher()
    if dispatcher is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Central logging is not running.")
    event = {
        "event": "MyKhaya remote syslog test",
        "event_type": "syslog_test",
        "level": "info",
        "request_id": getattr(request.state, "request_id", None),
    }
    try:
        delivered = await dispatcher.enqueue_and_wait(event, bypass_filters=True)
    except TimeoutError as exc:
        platform_audit(
            db,
            request,
            context,
            "central_logging.syslog_test_failed",
            "platform_setting",
            reason=body.reason,
            outcome="failure",
            failure_category=type(exc).__name__,
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The remote syslog destination could not be reached."
        ) from exc
    if not delivered:
        platform_audit(
            db,
            request,
            context,
            "central_logging.syslog_test_failed",
            "platform_setting",
            reason=body.reason,
            outcome="failure",
            failure_category="dispatcher_delivery_failed",
        )
        await db.commit()
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The remote syslog destination could not be reached."
        )
    platform_audit(
        db,
        request,
        context,
        "central_logging.syslog_test_succeeded",
        "platform_setting",
        reason=body.reason,
        new={"event_type": "syslog_test"},
    )
    await db.commit()
    return {"message": "Syslog test message sent."}


def _holiday_source_payload(source: PlatformHolidaySource, cached_count: int) -> dict[str, Any]:
    return {
        "id": source.id,
        "country_code": source.country_code,
        "country_name": source.country_name,
        "flag_emoji": source.flag_emoji,
        "region_code": source.region_code,
        "region_name": source.region_name,
        "provider": source.provider,
        "source_url": source.source_url,
        "enabled": source.enabled,
        "sync_status": source.sync_status,
        "last_successful_sync": source.last_successful_sync,
        "next_scheduled_sync": source.next_scheduled_sync,
        "last_sync_error": source.last_sync_error,
        "cached_holiday_count": cached_count,
    }


@router.get("/calendar/holiday-calendars")
async def holiday_calendars(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)), db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    sources = (
        await db.scalars(
            select(PlatformHolidaySource).order_by(
                PlatformHolidaySource.country_name, PlatformHolidaySource.region_name
            )
        )
    ).all()
    counts = dict(
        (
            await db.execute(
                select(PlatformHolidayDate.source_id, func.count()).group_by(
                    PlatformHolidayDate.source_id
                )
            )
        ).all()
    )
    return [_holiday_source_payload(source, counts.get(source.id, 0)) for source in sources]


@router.put("/calendar/holiday-calendars/{source_id}")
async def update_holiday_calendar_source(
    source_id: uuid.UUID,
    body: HolidaySourceUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SETTINGS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    source = await db.scalar(
        select(PlatformHolidaySource).where(PlatformHolidaySource.id == source_id).with_for_update()
    )
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That holiday source could not be found.")
    previous = source.enabled
    source.enabled = body.enabled
    platform_audit(
        db,
        request,
        context,
        "calendar_holiday_source.updated",
        "holiday_source",
        source.id,
        reason=body.reason,
        previous={"enabled": previous},
        new={"enabled": body.enabled},
    )
    await db.commit()
    count = await db.scalar(
        select(func.count())
        .select_from(PlatformHolidayDate)
        .where(PlatformHolidayDate.source_id == source.id)
    )
    return _holiday_source_payload(source, count or 0)


@router.post("/calendar/holiday-calendars/{source_id}/sync")
async def sync_holiday_calendar_source(
    source_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    source = await db.scalar(
        select(PlatformHolidaySource).where(PlatformHolidaySource.id == source_id).with_for_update()
    )
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That holiday source could not be found.")
    count = await sync_holiday_source(db, source)
    platform_audit(
        db,
        request,
        context,
        "calendar_holiday_source.sync_requested",
        "holiday_source",
        source.id,
        reason=body.reason,
        new={"status": source.sync_status, "count": count},
    )
    await db.commit()
    cached = await db.scalar(
        select(func.count())
        .select_from(PlatformHolidayDate)
        .where(PlatformHolidayDate.source_id == source.id)
    )
    return _holiday_source_payload(source, cached or 0)


@router.put("/settings/{key}")
async def update_setting(
    key: str,
    body: SettingUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SETTINGS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    if key in ENVIRONMENT_ONLY_KEYS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "This setting is managed by the deployment environment and cannot be changed here.",
        )
    definition = SETTINGS_SCHEMA.get(key)
    if definition is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That setting does not exist.")
    try:
        validate_setting_value(definition, body.value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if (
        key == "email_verification_required"
        and body.value is False
        and settings.environment == "production"
        and settings.email_verification_enabled
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Email verification cannot be switched off in production.",
        )
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == key).with_for_update()
    )
    if row is None:
        effective_previous = resolve_environment_fallback(key, settings)
        previous_payload: dict[str, Any] = {
            key: None,
            "previous_effective_value": effective_previous,
            "previous_source": "environment_default" if effective_previous is not None else "unset",
        }
        value_payload: dict[str, Any] = {"value": body.value}
        if key == "home_migration_enabled" and body.value is True:
            value_payload["enabled_at"] = datetime.now(UTC).isoformat()
        row = PlatformSetting(key=key, value=value_payload, updated_by=context.administrator.id)
        db.add(row)
    else:
        previous_payload = {key: row.value.get("value"), "previous_source": "platform_admin"}
        value_payload = {
            **row.value,
            "value": body.value,
            **(
                {"health": row.value.get("health")}
                if key in {"driveway_dvla_enabled", "driveway_dvsa_enabled"}
                and row.value.get("health")
                else {}
            ),
        }
        if key == "home_migration_enabled":
            if body.value is True:
                value_payload["enabled_at"] = datetime.now(UTC).isoformat()
            else:
                value_payload.pop("enabled_at", None)
        row.value = value_payload
        row.updated_by = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "home_migration.enabled"
        if key == "home_migration_enabled" and body.value
        else ("home_migration.disabled" if key == "home_migration_enabled" else "setting.updated"),
        "setting",
        reason=body.reason,
        previous=previous_payload,
        new={key: body.value},
    )
    await db.commit()
    return {"key": key, "value": body.value, "risk": definition.risk}


@router.get("/integrations/dvla")
async def driveway_dvla_status(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == "driveway_dvla_enabled")
    )
    value = row.value if row else {}
    enabled = value.get("value") is True
    configured = settings.dvla_configured
    stored_health = dict(value.get("health") or {})
    # State always reflects live configuration/toggle state, never a stale
    # value left over from before a credential was removed or the provider
    # was disabled — only the last-success/last-failure history below is
    # allowed to be historical.
    if not configured:
        state = "Not configured"
    elif not enabled:
        state = "Disabled"
    else:
        state = stored_health.get("state", "Unknown")
    return {
        "enabled": enabled,
        "configured": configured,
        "environment": settings.dvla_environment_label,
        "endpoint": settings.dvla_active_endpoint,
        "health": {"state": state},
        "last_success_at": stored_health.get("last_success_at"),
        "last_success_summary": stored_health.get("last_success_summary"),
        "last_failure_at": stored_health.get("last_failure_at"),
        "last_failure_summary": stored_health.get("last_failure_summary"),
    }


@router.post("/integrations/dvla/test")
async def driveway_dvla_test(
    body: DrivewayDvlaTestRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    if not settings.dvla_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "DVLA is not configured.")
    assert settings.dvla_active_api_key is not None and settings.dvla_active_endpoint is not None
    environment_label = settings.dvla_environment_label or "DVLA"
    provider = UKDVLAProvider(
        settings.dvla_active_api_key, settings.dvla_active_endpoint, settings=settings
    )
    try:
        await provider.lookup(body.registration)
        result = {"state": "Healthy", "message": f"DVLA {environment_label} connection successful."}
    except VehicleLookupNotFound:
        result = {
            "state": "Healthy",
            "message": "Vehicle registration was not found, but the DVLA connection is working.",
        }
    except VehicleLookupAuthFailed:
        result = {"state": "Unavailable", "message": "DVLA authentication failed."}
    except VehicleLookupUnavailable:
        result = {"state": "Unavailable", "message": "DVLA service is unavailable."}
    except (DvlaBudgetExceeded, DvlaRedisUnavailable):
        result = {
            "state": "Unavailable",
            "message": "DVLA request budget or Redis is temporarily unavailable.",
        }
    row = await db.scalar(
        select(PlatformSetting)
        .where(PlatformSetting.key == "driveway_dvla_enabled")
        .with_for_update()
    )
    if row is None:
        row = PlatformSetting(
            key="driveway_dvla_enabled", value={"value": False}, updated_by=context.administrator.id
        )
        db.add(row)
    health = dict(row.value.get("health") or {})
    now = datetime.now(UTC).isoformat()
    health["state"] = result["state"]
    if result["state"] == "Healthy":
        health["last_success_at"] = now
        health["last_success_summary"] = result["message"]
    else:
        health["last_failure_at"] = now
        health["last_failure_summary"] = result["message"]
    row.value = {**row.value, "health": health}
    platform_audit(
        db,
        request,
        context,
        "driveway.dvla.test_connection",
        "integration",
        reason=body.reason,
        new={"state": result["state"]},
    )
    await db.commit()
    return result


@router.get("/integrations/dvsa")
async def driveway_dvsa_status(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Operational state only. Credentials are deployment secrets and are
    never returned — only whether they are configured."""
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == "driveway_dvsa_enabled")
    )
    value = row.value if row else {}
    enabled = value.get("value") is True
    stored_health = dict(value.get("health") or {})
    if not settings.dvsa_configured:
        state = "Not configured"
    elif not settings.dvsa_enabled or not enabled:
        state = "Disabled"
    else:
        state = stored_health.get("state", "Unknown")
    return {
        "enabled": enabled,
        "deployment_enabled": settings.dvsa_enabled,
        "configured": settings.dvsa_configured,
        "environment": settings.dvsa_environment_label,
        "health": {"state": state},
        "last_success_at": stored_health.get("last_success_at"),
        "last_failure_at": stored_health.get("last_failure_at"),
        "last_failure_category": stored_health.get("last_failure_category"),
    }


@router.post("/integrations/dvsa/test")
async def driveway_dvsa_test(
    body: DrivewayDvsaTestRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Token + one MOT lookup with an operator-supplied registration, to
    prove credentials and connectivity. The registration is not stored,
    logged or audited; only the resulting state is."""
    require_recent_auth(context, settings)
    if not settings.dvsa_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "DVSA is not configured.")
    try:
        # Module reference (not a bound name): one provider seam for every caller.
        await driveway_mot.build_provider(settings).fetch(body.registration)
        result = {"state": "Healthy", "message": "DVSA MOT History connection successful."}
        category = None
    except MotVehicleNotFound:
        result = {
            "state": "Healthy",
            "message": "No MOT record for that registration, but the DVSA connection is working.",
        }
        category = None
    except MotAuthFailed:
        result = {"state": "Unavailable", "message": "DVSA authentication failed."}
        category = "auth_failed"
    except MotRateLimited:
        result = {"state": "Degraded", "message": "DVSA rate limit reached."}
        category = "rate_limited"
    except MotLookupError as exc:
        result = {"state": "Unavailable", "message": "DVSA MOT History is unavailable."}
        category = exc.category
    row = await db.scalar(
        select(PlatformSetting)
        .where(PlatformSetting.key == "driveway_dvsa_enabled")
        .with_for_update()
    )
    if row is None:
        row = PlatformSetting(
            key="driveway_dvsa_enabled", value={"value": False}, updated_by=context.administrator.id
        )
        db.add(row)
    health = dict(row.value.get("health") or {})
    now = datetime.now(UTC).isoformat()
    health["state"] = result["state"]
    if category is None:
        health["last_success_at"] = now
    else:
        health["last_failure_at"] = now
        health["last_failure_category"] = category
    row.value = {**row.value, "health": health}
    platform_audit(
        db,
        request,
        context,
        "driveway.dvsa.test_connection",
        "integration",
        reason=body.reason,
        new={"state": result["state"]},
    )
    await db.commit()
    return result


@router.get("/modules")
async def modules(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)), db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = {row.key: row for row in (await db.scalars(select(FeatureFlag))).all()}
    return [
        {
            "key": FeatureKey(module.id),
            "name": module.name,
            "description": module.description,
            "category": module.category,
            "dependencies": module.dependencies,
            "enabled": rows[FeatureKey(module.id)].enabled
            if FeatureKey(module.id) in rows
            else False,
            "release_state": (
                rows[FeatureKey(module.id)].release_state or module.release_state.value
                if FeatureKey(module.id) in rows
                else module.release_state.value
            ),
        }
        for module in feature_modules()
    ]


@router.put("/modules/{key}")
async def update_module(
    key: FeatureKey,
    body: ModuleUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    # Phase 3A: a hidden module (Tasks, Plans — retired/not-yet-built) must
    # stay unavailable unless deliberately promoted through code/release
    # governance, never through this lifecycle control — see
    # module_registry.feature_modules' matching read-side exclusion from
    # PCC's global catalogue. This is enforced against the module's static
    # registry release_state, never the FeatureFlag row's own stored one
    # (which an earlier write could already have drifted) — the registry is
    # the actual authority is_feature_enabled consults for the hidden check.
    if module_definition(key.value).release_state == ReleaseState.hidden:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{key.value} is not a released module and cannot be managed here.",
        )
    row = await db.scalar(select(FeatureFlag).where(FeatureFlag.key == key).with_for_update())
    previous = row.enabled if row else False
    previous_state = (
        row.release_state
        if row and row.release_state
        else module_definition(key.value).release_state.value
    )
    if row is None:
        row = FeatureFlag(
            key=key,
            enabled=body.enabled,
            release_state=body.release_state.value,
            updated_by=context.administrator.id,
        )
        db.add(row)
    else:
        row.enabled = body.enabled
        row.release_state = body.release_state.value
        row.updated_by = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "module.updated",
        "module",
        reason=body.reason,
        previous={"key": key.value, "enabled": previous, "release_state": previous_state},
        new={
            "key": key.value,
            "enabled": body.enabled,
            "release_state": body.release_state.value,
        },
    )
    await db.commit()
    return {"key": key, "enabled": body.enabled, "release_state": body.release_state}


@router.get("/auth/providers")
async def authentication_provider_configuration(
    _: PlatformContext = Depends(require_roles(*OPERATORS)),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """PCC-safe provider state; credentials are deployment-managed."""
    return {"providers": [item.public_dict() for item in external_auth_provider_statuses(settings)]}


@router.post("/auth/providers/{provider}/test")
async def test_authentication_provider_configuration(
    provider: str,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object | None]:
    """Validate deployment configuration without contacting a provider.

    A real Apple OAuth test requires provider credentials and callback
    configuration that are not present in this environment. This endpoint is
    deliberately limited to safe local completeness checks and is protected by
    the existing recent-auth and audit controls.
    """
    if provider not in {"apple", "google"}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That sign-in provider is not supported.")
    require_recent_auth(context, settings)
    result = external_auth_provider_status(settings, "apple" if provider == "apple" else "google")
    platform_audit(
        db,
        request,
        context,
        "APPLE_PROVIDER_CONFIG_TESTED",
        "auth_provider",
        reason=f"Validated {provider} deployment configuration.",
        new={"provider": provider, "state": result.state, "configured": result.configured},
    )
    await db.commit()
    return result.public_dict()


@router.get("/security", response_model=PageResponse)
async def security_events(
    event_type: str | None = Query(default=None, max_length=80),
    severity: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*SECURITY)),
    db: AsyncSession = Depends(get_db),
) -> PageResponse:
    """Includes `source_ip` for every event, Owners included — accepted by
    design (NEW-001 from the Platform Control Centre security re-review):
    the Security role's job is monitoring security activity platform-wide,
    which requires seeing where that activity came from regardless of whose
    account it belongs to. This is deliberately a narrower grant than
    `GET /administrators/{id}/security` (PCC-SEC-006), which withholds an
    Owner's session/credential detail from Security entirely — visibility
    into "this IP touched this event" here is not the same as visibility
    into "here is this Owner's live session inventory" there, and it does
    not carry any authority to act on an Owner's account (MFA reset stays
    Owner-only for Owner targets — PCC-SEC-001; individual session revoke
    stays self-only regardless of role — see revoke_own_session). See
    test_platform_security_remediation.py's
    test_security_role_can_see_owner_related_audit_events_but_not_full_detail_or_control
    for the regression test proving this exact boundary."""
    filters = []
    if event_type:
        filters.append(SecurityEvent.event_type == event_type)
    if severity:
        filters.append(SecurityEvent.severity == severity)
    where = and_(*filters)
    total = await db.scalar(select(func.count(SecurityEvent.id)).where(where)) or 0
    rows = (
        await db.scalars(
            select(SecurityEvent)
            .where(where)
            .order_by(SecurityEvent.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return PageResponse(
        items=[
            {
                "id": row.id,
                "created_at": row.created_at,
                "event_type": row.event_type,
                "severity": row.severity,
                "outcome": row.outcome,
                "user_id": row.user_id,
                "administrator_id": row.administrator_id,
                "source_ip": row.source_ip,
                "request_id": row.request_id,
                "detail": row.safe_detail,
            }
            for row in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/audit", response_model=PageResponse)
async def audit_events(
    action: str | None = Query(default=None, max_length=100),
    outcome: str | None = Query(default=None, max_length=30),
    request_id: str | None = Query(default=None, max_length=80),
    # Matches an administrator who was either the actor or the target of the
    # event — the same "belongs to this administrator's history" definition
    # the Administrator detail page's Activity tab needs, now computed by the
    # query instead of fetched-then-filtered client-side.
    administrator_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*SECURITY)),
    db: AsyncSession = Depends(get_db),
) -> PageResponse:
    """Same NEW-001 policy as security_events above: Security sees
    `source_ip` on every audit row, including rows about an Owner — accepted
    by design, not a PCC-SEC-006 gap. See that function's docstring."""
    filters = []
    if action:
        filters.append(AdministrativeAuditEvent.action == action)
    if outcome:
        filters.append(AdministrativeAuditEvent.outcome == outcome)
    if request_id:
        filters.append(AdministrativeAuditEvent.request_id == request_id)
    if administrator_id:
        filters.append(
            or_(
                AdministrativeAuditEvent.administrator_id == administrator_id,
                AdministrativeAuditEvent.target_id == administrator_id,
            )
        )
    where = and_(*filters)
    total = await db.scalar(select(func.count(AdministrativeAuditEvent.id)).where(where)) or 0
    rows = (
        await db.scalars(
            select(AdministrativeAuditEvent)
            .where(where)
            .order_by(AdministrativeAuditEvent.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return PageResponse(
        items=[
            {
                "id": row.id,
                "created_at": row.created_at,
                "administrator_id": row.administrator_id,
                "administrator_role": row.administrator_role,
                "action": row.action,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "outcome": row.outcome,
                "reason": row.reason,
                "source_ip": row.source_ip,
                "request_id": row.request_id,
                "session_reference": row.session_reference,
                "previous_values": row.previous_values,
                "new_values": row.new_values,
                "failure_category": row.failure_category,
            }
            for row in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/administrators")
async def administrators(
    _: PlatformContext = Depends(require_roles(PlatformRole.owner)),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.scalars(select(PlatformAdministrator).order_by(PlatformAdministrator.created_at))
    ).all()
    return [
        {
            "id": row.id,
            "email": row.email,
            "display_name": row.display_name,
            "role": row.role,
            "active": row.is_active,
            "mfa_enrolled": row.mfa_enrolled,
            "last_login_at": row.last_login_at,
        }
        for row in rows
    ]


async def _get_smtp_settings_row(db: AsyncSession) -> PlatformSmtpSettings | None:
    row: PlatformSmtpSettings | None = await db.scalar(select(PlatformSmtpSettings).limit(1))
    return row


@router.get("/mail")
async def mail_configuration(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    pending = (
        await db.scalar(
            select(func.count(OutboxEvent.id)).where(
                OutboxEvent.topic == "notification.email", OutboxEvent.processed_at.is_(None)
            )
        )
        or 0
    )
    last_success = await db.scalar(
        select(func.max(WorkerJobRecord.finished_at)).where(
            WorkerJobRecord.topic == "notification.email", WorkerJobRecord.status == "completed"
        )
    )
    failures = (
        await db.scalars(
            select(WorkerJobRecord)
            .where(
                WorkerJobRecord.topic == "notification.email",
                WorkerJobRecord.status == "failed",
            )
            .order_by(WorkerJobRecord.finished_at.desc())
            .limit(10)
        )
    ).all()
    config = await resolve_smtp_config(settings, db)
    row = await _get_smtp_settings_row(db)
    failure_labels: dict[uuid.UUID, str] = {}
    for failure in failures:
        if failure.outbox_event_id is None:
            continue
        source_event = await db.get(OutboxEvent, failure.outbox_event_id)
        notification_type = source_event.payload.get("notification_type") if source_event else None
        if notification_type:
            failure_labels[failure.id] = notification_type
    return {
        "configured": config.configured,
        "transport": "SMTP" if config.configured else None,
        "sender_identity": config.sender if config.configured else None,
        "queue_depth": pending,
        "last_successful_delivery": last_success,
        "recent_failures": [
            {
                "id": row.id,
                "job_type": failure_labels.get(row.id, row.topic),
                "failed_at": row.finished_at,
                "safe_failure_message": row.error,
            }
            for row in failures
        ],
        "managed_by": config.source,
        "smtp_settings": {
            "enabled": row.enabled if row else False,
            "host": row.host if row else "",
            "port": row.port if row else 587,
            "connection_security": row.connection_security.value if row else "starttls",
            "auth_enabled": row.auth_enabled if row else False,
            "username": row.username if row else None,
            "password_configured": bool(row.encrypted_password) if row else False,
            "sender_name": row.sender_name if row else "MyKhaya",
            "sender_email": row.sender_email if row else "",
            "reply_to": row.reply_to if row else None,
            "timeout_seconds": row.timeout_seconds if row else 10,
            "updated_at": row.updated_at if row else None,
            "editable": True,
        },
    }


@router.put("/mail/smtp-settings")
async def update_smtp_settings(
    body: SmtpSettingsUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    row = await _get_smtp_settings_row(db)
    was_enabled = row.enabled if row else False
    had_password = bool(row.encrypted_password) if row else False

    if row is None:
        row = PlatformSmtpSettings()
        db.add(row)

    if body.enabled and body.auth_enabled and not body.password and not had_password:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "A password is required when authentication is enabled.",
        )

    row.enabled = body.enabled
    row.host = body.host.strip()
    row.port = body.port
    row.connection_security = SmtpConnectionSecurity(body.connection_security)
    row.auth_enabled = body.auth_enabled
    row.username = body.username.strip() if body.username else None
    row.sender_name = body.sender_name.strip()
    row.sender_email = body.sender_email.strip()
    row.reply_to = body.reply_to.strip() if body.reply_to else None
    row.timeout_seconds = body.timeout_seconds
    row.updated_by_administrator_id = context.administrator.id

    credentials_replaced = False
    if body.password:
        row.encrypted_password = encrypt_secret(settings, body.password)
        credentials_replaced = True
    elif not body.auth_enabled:
        row.encrypted_password = None
        row.username = None

    platform_audit(
        db,
        request,
        context,
        "smtp.settings_changed",
        "smtp_settings",
        reason=body.reason,
        new={
            "enabled": row.enabled,
            "host": row.host,
            "port": row.port,
            "connection_security": row.connection_security.value,
            "auth_enabled": row.auth_enabled,
        },
    )
    if credentials_replaced:
        platform_audit(
            db, request, context, "smtp.credentials_replaced", "smtp_settings", reason=body.reason
        )
    if was_enabled and not row.enabled:
        platform_audit(db, request, context, "smtp.disabled", "smtp_settings", reason=body.reason)
    await db.commit()
    return {"message": "SMTP settings saved."}


@router.post("/mail/smtp-settings/clear-password")
async def clear_smtp_password(
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    require_recent_auth(context, settings)
    row = await _get_smtp_settings_row(db)
    if row is None or not row.encrypted_password:
        raise HTTPException(status.HTTP_409_CONFLICT, "No stored SMTP password to clear.")
    row.encrypted_password = None
    row.username = None
    row.updated_by_administrator_id = context.administrator.id
    platform_audit(
        db, request, context, "smtp.credentials_replaced", "smtp_settings", reason=body.reason
    )
    await db.commit()
    return {"message": "Stored SMTP credentials cleared."}


@router.post("/mail/test")
async def send_test_email(
    body: TestEmailRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    require_recent_auth(context, settings)
    await enforce_rate_limit(request, settings, "platform-test-email", 3, 300)
    config = await resolve_smtp_config(settings, db)
    if not config.configured:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is not configured.")
    try:
        await asyncio.to_thread(
            send_email,
            config,
            str(body.recipient),
            "MyKhaya test email",
            "This test confirms that the MyKhaya deployment can deliver email.",
        )
    except Exception as exc:
        platform_audit(
            db,
            request,
            context,
            "email.test_failed",
            "email_transport",
            reason=body.reason,
            new={"recipient_domain": str(body.recipient).rsplit("@", 1)[-1]},
            outcome="failure",
            failure_category=type(exc).__name__,
        )
        await db.commit()
        await log.awarning("platform_test_email_failed", error=type(exc).__name__)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "The test email could not be delivered. Check the email transport.",
        ) from exc
    platform_audit(
        db,
        request,
        context,
        "email.test_sent",
        "email_transport",
        reason=body.reason,
        new={"recipient_domain": str(body.recipient).rsplit("@", 1)[-1]},
    )
    await db.commit()
    return {"message": "Test email delivered successfully."}


async def _get_push_settings_row(db: AsyncSession) -> PlatformPushSettings | None:
    row: PlatformPushSettings | None = await db.scalar(select(PlatformPushSettings).limit(1))
    return row


async def _native_push_environment_breakdown(db: AsyncSession) -> dict[str, int]:
    """Buckets every currently-active (non-disabled) NativePushDevice row by
    its APNs environment. `apns_environment IS NULL` predates per-device
    provenance (migration 0075) and is reported as "legacy" — see
    push.send_apns's own comment on why NULL has always meant production for
    delivery purposes; that delivery behaviour is unchanged here, this is
    read-only reporting. Any value other than the two the check constraint
    allows is defensively folded into "legacy" too, rather than raising."""
    rows = (
        await db.execute(
            select(NativePushDevice.apns_environment, func.count(NativePushDevice.id))
            .where(NativePushDevice.disabled_at.is_(None))
            .group_by(NativePushDevice.apns_environment)
        )
    ).all()
    counts = {"production": 0, "sandbox": 0, "legacy": 0}
    for environment, count in rows:
        counts[environment if environment in ("production", "sandbox") else "legacy"] += count
    return counts


@router.get("/push")
async def push_configuration(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    config = await resolve_push_config(settings, db)
    row = await _get_push_settings_row(db)
    # Deliberately named `active_subscriptions` (kept) and
    # `active_web_subscriptions` (new, explicit) for the exact same value —
    # this has only ever counted Web Push (VAPID) subscriptions, never
    # NativePushDevice rows. See docs/architecture/notification-engine.md
    # "Native push (APNs / FCM)" and the PCC push audit this corrects.
    active_web_subscriptions = (
        await db.scalar(
            select(func.count(PushSubscription.id)).where(PushSubscription.disabled_at.is_(None))
        )
        or 0
    )
    active_native_registrations = (
        await db.scalar(
            select(func.count(NativePushDevice.id)).where(NativePushDevice.disabled_at.is_(None))
        )
        or 0
    )
    users_with_active_native_push = (
        await db.scalar(
            select(func.count(func.distinct(NativePushDevice.user_id))).where(
                NativePushDevice.disabled_at.is_(None)
            )
        )
        or 0
    )
    native_environment_breakdown = await _native_push_environment_breakdown(db)
    failures = (
        await db.scalars(
            select(NotificationDelivery)
            .where(
                NotificationDelivery.channel == NotificationChannel.push,
                NotificationDelivery.status == NotificationDeliveryStatus.failed,
            )
            .order_by(NotificationDelivery.attempted_at.desc())
            .limit(10)
        )
    ).all()
    # One extra lookup to describe *which* native device failed (platform,
    # APNs environment) — the failure query's own WHERE clause (channel/
    # status) is unchanged; this only enriches what's already selected.
    failed_native_device_ids = [
        row.native_push_device_id for row in failures if row.native_push_device_id
    ]
    native_devices_by_id: dict[uuid.UUID, NativePushDevice] = (
        {
            device.id: device
            for device in (
                await db.scalars(
                    select(NativePushDevice).where(
                        NativePushDevice.id.in_(failed_native_device_ids)
                    )
                )
            ).all()
        }
        if failed_native_device_ids
        else {}
    )
    return {
        "configured": config.configured,
        "managed_by": config.source,
        "public_key": config.public_key,
        "active_subscriptions": active_web_subscriptions,
        "active_web_subscriptions": active_web_subscriptions,
        "active_native_registrations": active_native_registrations,
        "users_with_active_native_push": users_with_active_native_push,
        "native_registrations_by_environment": native_environment_breakdown,
        "recent_failures": [
            {
                "id": row.id,
                "notification_type": row.notification_type,
                "failed_at": row.attempted_at,
                "safe_failure_message": row.sanitised_failure_reason,
                # A failure row is always exactly one device's delivery
                # attempt, never "the whole notification" or "the whole
                # user" — these fields exist so the UI can say so explicitly
                # rather than implying a total failure. See the PCC push
                # audit ("Recent failures audit") this corrects.
                "channel": "native" if row.native_push_device_id else "web",
                "platform": (
                    native_devices_by_id[row.native_push_device_id].platform
                    if row.native_push_device_id in native_devices_by_id
                    else None
                ),
                "apns_environment": (
                    native_devices_by_id[row.native_push_device_id].apns_environment
                    if row.native_push_device_id in native_devices_by_id
                    else None
                ),
                "recipient_user_id": row.recipient_user_id,
                "native_push_device_id": row.native_push_device_id,
                "push_subscription_id": row.push_subscription_id,
            }
            for row in failures
        ],
        "push_settings": {
            "enabled": row.enabled if row else False,
            "subject": row.subject if row else None,
            "vapid_public_key": row.vapid_public_key if row else None,
            "private_key_configured": bool(row.encrypted_vapid_private_key) if row else False,
            "updated_at": row.updated_at if row else None,
            "editable": config.source != "environment",
        },
    }


@router.get("/push/native-devices", response_model=PageResponse)
async def native_push_device_list(
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=25, ge=1, le=100),
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> PageResponse:
    """Read-only drill-down for `native_push_devices` — the PCC push audit
    found there was previously no way to browse these at all except as a
    side effect of sending one named user a test push. Deliberately never
    selects/returns `NativePushDevice.token` (raw APNs/FCM device token) or
    any provider credential — same "never return a secret" rule as every
    other PCC read endpoint. Includes disabled rows (Status distinguishes
    them) so an operator can see a device's full history, not just the
    currently-active set already summarised on `GET /push`."""
    total = await db.scalar(select(func.count(NativePushDevice.id))) or 0
    rows = (
        await db.scalars(
            select(NativePushDevice)
            .order_by(NativePushDevice.created_at.desc(), NativePushDevice.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    user_ids = [row.user_id for row in rows]
    users_by_id: dict[uuid.UUID, User] = (
        {
            user.id: user
            for user in (await db.scalars(select(User).where(User.id.in_(user_ids)))).all()
        }
        if user_ids
        else {}
    )
    return PageResponse(
        items=[
            {
                "id": row.id,
                "user_id": row.user_id,
                "display_name": (
                    users_by_id[row.user_id].display_name if row.user_id in users_by_id else None
                ),
                "email": users_by_id[row.user_id].email if row.user_id in users_by_id else None,
                "platform": row.platform,
                "device_label": row.device_label,
                "installation_id": row.installation_id,
                "apns_environment": row.apns_environment,
                "last_seen_at": row.last_seen_at,
                "disabled_at": row.disabled_at,
                "disabled_reason": row.disabled_reason,
                "disabled_source": row.disabled_source,
            }
            for row in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


PLATFORM_ADMIN_DISABLE_REASON = "Disabled by Platform Admin"


async def _get_native_push_device_or_404(
    db: AsyncSession, device_id: uuid.UUID
) -> NativePushDevice:
    device = await db.get(NativePushDevice, device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Native push registration not found.")
    return device


@router.post("/push/native-devices/{device_id}/disable")
async def disable_native_push_device(
    device_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Disables one MyKhaya server-side push registration only — never the
    device's OS notification permission. Sets `disabled_source =
    platform_admin`, the one value register_native_device()'s upsert treats
    as non-reactivating: if the app is still installed and OS permission
    remains granted, it may still call the registration endpoint again, but
    that call will refresh technical fields (token/device_label/last_seen_at)
    without clearing the disabled state. See mykhaya.models.
    NativePushDisabledSource and routers.notifications.register_native_device.
    """
    require_recent_auth(context, settings)
    device = await _get_native_push_device_or_404(db, device_id)
    previous = {
        "disabled_at": device.disabled_at.isoformat() if device.disabled_at else None,
        "disabled_source": device.disabled_source.value if device.disabled_source else None,
    }
    device.disabled_at = datetime.now(UTC)
    device.disabled_reason = PLATFORM_ADMIN_DISABLE_REASON
    device.disabled_source = NativePushDisabledSource.platform_admin
    platform_audit(
        db,
        request,
        context,
        "push.native_device_disabled",
        "native_push_device",
        device_id,
        reason=body.reason,
        previous=previous,
        new={"disabled_source": NativePushDisabledSource.platform_admin.value},
    )
    await db.commit()
    return {"message": "Native push registration disabled."}


@router.post("/push/native-devices/{device_id}/enable")
async def enable_native_push_device(
    device_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """The only way back for a Platform-Admin-disabled registration — the
    app's own natural re-registration deliberately cannot clear this state
    (see disable_native_push_device above), so restoring delivery
    eligibility is always an explicit, audited operator action."""
    require_recent_auth(context, settings)
    device = await _get_native_push_device_or_404(db, device_id)
    previous = {
        "disabled_at": device.disabled_at.isoformat() if device.disabled_at else None,
        "disabled_reason": device.disabled_reason,
        "disabled_source": device.disabled_source.value if device.disabled_source else None,
    }
    device.disabled_at = None
    device.disabled_reason = None
    device.disabled_source = None
    platform_audit(
        db,
        request,
        context,
        "push.native_device_enabled",
        "native_push_device",
        device_id,
        reason=body.reason,
        previous=previous,
        new={"disabled_source": None},
    )
    await db.commit()
    return {"message": "Native push registration re-enabled."}


@router.put("/push/vapid-settings")
async def update_push_settings(
    body: PushVapidSettingsUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    if settings.push_delivery_configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Push is managed by the deployment environment and cannot be changed here.",
        )
    row = await _get_push_settings_row(db)
    if row is None or not row.vapid_public_key:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Generate a VAPID key pair before enabling push notifications.",
        )
    was_enabled = row.enabled
    row.enabled = body.enabled
    row.subject = body.subject
    row.updated_by_administrator_id = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "push.settings_changed",
        "push_settings",
        reason=body.reason,
        new={"enabled": row.enabled, "subject": row.subject},
    )
    if was_enabled and not row.enabled:
        platform_audit(db, request, context, "push.disabled", "push_settings", reason=body.reason)
    await db.commit()
    return {"message": "Push settings saved."}


@router.post("/push/vapid-settings/generate-keys")
async def generate_push_keys(
    body: PushGenerateKeysRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    if settings.push_delivery_configured:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Push is managed by the deployment environment and cannot be changed here.",
        )
    row = await _get_push_settings_row(db)
    if row is not None and row.vapid_public_key and not body.rotate:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A key pair already exists. Confirm rotation to replace it.",
        )
    public_key, private_key = generate_vapid_keypair()
    if row is None:
        row = PlatformPushSettings()
        db.add(row)
    rotating = bool(row.vapid_public_key)
    row.vapid_public_key = public_key
    row.encrypted_vapid_private_key = encrypt_secret(settings, private_key)
    row.updated_by_administrator_id = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "push.vapid_keys_rotated" if rotating else "push.vapid_keys_generated",
        "push_settings",
        reason=body.reason,
    )
    await db.commit()
    return {
        "message": (
            "New VAPID keys generated. Every previously registered device is now "
            "invalid and will stop receiving push until it re-subscribes."
            if rotating
            else "VAPID keys generated."
        ),
        "public_key": public_key,
    }


@router.post("/push/test")
async def send_test_push(
    body: PushTestRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    await enforce_rate_limit(request, settings, "platform-test-push", 3, 300)
    config = await resolve_push_config(settings, db)
    recipient = await db.scalar(select(User).where(User.email == normalise_email(body.recipient)))
    if recipient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No household member has that email.")
    subscriptions = (
        await db.scalars(
            select(PushSubscription).where(
                PushSubscription.user_id == recipient.id, PushSubscription.disabled_at.is_(None)
            )
        )
    ).all()
    native_devices = (
        await db.scalars(
            select(NativePushDevice).where(
                NativePushDevice.user_id == recipient.id,
                NativePushDevice.disabled_at.is_(None),
            )
        )
    ).all()
    if not config.configured and not native_devices:
        raise HTTPException(status.HTTP_409_CONFLICT, "Push is not configured.")
    if not subscriptions and not native_devices:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That member has no registered devices to test."
        )
    results = []
    for subscription in subscriptions:
        try:
            await asyncio.to_thread(
                send_push,
                config,
                subscription,
                {
                    "title": "MyKhaya test notification",
                    "body": "This confirms push notifications are working.",
                    "deep_link": {"type": "settings"},
                    "notification_type": "test_push",
                },
            )
            results.append(
                {"channel": "web", "device_label": subscription.device_label, "result": "accepted"}
            )
        except Exception as exc:
            # Covers both WebPushException (the push service rejected/failed the
            # request) and lower-level encoding errors from a malformed subscription
            # (e.g. corrupted or truncated keys) — either way this is a per-device
            # delivery failure, not a reason to fail the whole admin request.
            results.append(
                {
                    "channel": "web",
                    "device_label": subscription.device_label,
                    "result": type(exc).__name__,
                }
            )
            await log.awarning(
                "platform_test_push_device_failed",
                channel="web",
                error=type(exc).__name__,
                subscription_id=str(subscription.id),
            )
    for device in native_devices:
        try:
            delivery = await enqueue_native_push(
                db,
                device=device,
                recipient_user_id=recipient.id,
                notification_type="test_push",
                title="MyKhaya test notification",
                body="This confirms push notifications are working.",
                idempotency_key=f"platform-test:{uuid.uuid4()}:native:{device.id}",
                deep_link={"type": "settings"},
            )
            results.append(
                {
                    "channel": "native",
                    "platform": device.platform,
                    "device_label": device.device_label,
                    "result": "queued",
                    "delivery_id": str(delivery.id),
                    "device_id": str(device.id),
                    # APNs environment only means anything for iOS devices —
                    # FCM has no sandbox/production split, so this key stays
                    # `None` for Android rather than a misleading default.
                    # NULL on a legacy iOS row predates per-device provenance
                    # and has always meant production (see push.send_apns).
                    "environment": (
                        (device.apns_environment or "production")
                        if device.platform == "ios"
                        else None
                    ),
                }
            )
        except Exception as exc:
            results.append(
                {
                    "channel": "native",
                    "device_label": device.device_label,
                    "result": type(exc).__name__,
                }
            )
            await log.awarning(
                "platform_test_push_device_failed",
                channel="native",
                error=type(exc).__name__,
                device_id=str(device.id),
            )
    any_accepted = any(r["result"] == "accepted" for r in results)
    platform_audit(
        db,
        request,
        context,
        "push.test_sent" if any_accepted else "push.test_failed",
        "push_transport",
        reason=body.reason,
        new={
            "recipient_domain": str(body.recipient).rsplit("@", 1)[-1],
            "device_count": len(results),
        },
        outcome="succeeded" if any_accepted else "failure",
    )
    await db.commit()
    return {"results": results}


async def _get_stripe_settings_row(db: AsyncSession) -> PlatformStripeSettings | None:
    row: PlatformStripeSettings | None = await db.scalar(select(PlatformStripeSettings).limit(1))
    return row


def _last4(secret: str | None) -> str | None:
    return secret[-4:] if secret and len(secret) >= 4 else None


def _stripe_id(value: object) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        raw_id = value.get("id")
        return str(raw_id) if raw_id else None
    return None


def _stripe_mode_settings_response(
    row: PlatformStripeSettings | None, settings: Settings, mode: Literal["test", "live"]
) -> StripeModeSettingsResponse:
    """Metadata only — configured/last4, never the decrypted secret value.
    See docs/security/platform-administration-security.md#stripe-settings."""
    if row is None:
        return StripeModeSettingsResponse(
            publishable_key=None,
            secret_key_configured=False,
            secret_key_last4=None,
            webhook_secret_configured=False,
            webhook_secret_last4=None,
            family_monthly_price_id=None,
            family_annual_price_id=None,
            ultimate_monthly_price_id=None,
            ultimate_annual_price_id=None,
        )
    if mode == "test":
        publishable_key = row.test_publishable_key
        encrypted_secret_key = row.encrypted_test_secret_key
        encrypted_webhook_secret = row.encrypted_test_webhook_secret
        monthly_price_id = row.test_family_monthly_price_id
        annual_price_id = row.test_family_annual_price_id
        ultimate_monthly_price_id = row.test_ultimate_monthly_price_id
        ultimate_annual_price_id = row.test_ultimate_annual_price_id
    else:
        publishable_key = row.live_publishable_key
        encrypted_secret_key = row.encrypted_live_secret_key
        encrypted_webhook_secret = row.encrypted_live_webhook_secret
        monthly_price_id = row.live_family_monthly_price_id
        annual_price_id = row.live_family_annual_price_id
        ultimate_monthly_price_id = row.live_ultimate_monthly_price_id
        ultimate_annual_price_id = row.live_ultimate_annual_price_id

    def _decrypted_last4(ciphertext: str | None) -> str | None:
        if not ciphertext:
            return None
        try:
            return _last4(decrypt_stripe_secret(settings, ciphertext))
        except SecretDecryptionError:
            return None

    return StripeModeSettingsResponse(
        publishable_key=publishable_key,
        secret_key_configured=bool(encrypted_secret_key),
        secret_key_last4=_decrypted_last4(encrypted_secret_key),
        webhook_secret_configured=bool(encrypted_webhook_secret),
        webhook_secret_last4=_decrypted_last4(encrypted_webhook_secret),
        family_monthly_price_id=monthly_price_id,
        family_annual_price_id=annual_price_id,
        ultimate_monthly_price_id=ultimate_monthly_price_id,
        ultimate_annual_price_id=ultimate_annual_price_id,
    )


@router.get("/payments/stripe", response_model=StripeConfigurationResponse)
async def stripe_configuration(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeConfigurationResponse:
    """Read-only Stripe configuration + webhook health for the Payments settings
    page. Never returns a decrypted secret — only *_configured/*_last4 metadata,
    the same convention as the Email/Push settings endpoints. See
    docs/architecture/platform-control-centre.md#stripe-configuration-precedence."""
    config = await resolve_stripe_config(settings, db)
    row = await _get_stripe_settings_row(db)
    webhook = (await current_platform_health(db, settings)).stripe_webhook
    diagnostic_rows = (
        await db.scalars(
            select(StripeBillingDiagnostic)
            .order_by(StripeBillingDiagnostic.created_at.desc())
            .limit(50)
        )
    ).all()

    def diagnostic_response(row: StripeBillingDiagnostic) -> StripeBillingDiagnosticResponse:
        return StripeBillingDiagnosticResponse(
            id=row.id,
            created_at=row.created_at,
            source=row.source,
            stripe_mode=row.stripe_mode,
            stage=row.stage,
            result=row.result,
            stripe_event_id=row.stripe_event_id,
            checkout_session_id=row.checkout_session_id,
            stripe_customer_id=row.stripe_customer_id,
            stripe_subscription_id=row.stripe_subscription_id,
            group_id=row.group_id,
            stripe_subscription_status=row.stripe_subscription_status,
            stored_subscription_status=row.stored_subscription_status,
            stored_plan=row.stored_plan,
            effective_plan=row.effective_plan,
            safe_error_code=row.safe_error_code,
            safe_error_message=row.safe_error_message,
        )

    latest_checkout = next(
        (row for row in diagnostic_rows if row.source == "checkout_confirmation"), None
    )
    latest_webhook = next((row for row in diagnostic_rows if row.source == "webhook"), None)
    latest_reconciliation = next(
        (row for row in diagnostic_rows if row.source == "manual_reconciliation"), None
    )
    return StripeConfigurationResponse(
        configured=config.configured,
        enabled=row.enabled if row else False,
        acquisition_enabled=row.acquisition_enabled if row else config.acquisition_enabled,
        family_signups_enabled=row.family_signups_enabled if row else config.family_signups_enabled,
        ultimate_signups_enabled=row.ultimate_signups_enabled
        if row
        else config.ultimate_signups_enabled,
        mode=row.mode.value if row else config.mode,
        source=config.source,
        incomplete_reason=config.incomplete_reason,
        editable=config.source != "environment",
        updated_at=row.updated_at if row else None,
        test=_stripe_mode_settings_response(row, settings, "test"),
        live=_stripe_mode_settings_response(row, settings, "live"),
        webhook=StripeWebhookSummary(
            configured=webhook.configured,
            state=webhook.state,
            reason=webhook.reason,
            last_event_at=webhook.last_event_at,
            recent_failure_count=webhook.recent_failure_count,
            # No canonical public API base URL setting exists yet — this is the
            # fixed route path an operator combines with their API hostname when
            # registering the endpoint in the Stripe Dashboard.
            endpoint_url="/billing/stripe/webhook",
        ),
        diagnostics=StripeBillingDiagnosticsResponse(
            latest=diagnostic_response(diagnostic_rows[0]) if diagnostic_rows else None,
            latest_checkout=diagnostic_response(latest_checkout) if latest_checkout else None,
            latest_webhook=diagnostic_response(latest_webhook) if latest_webhook else None,
            latest_reconciliation=(
                diagnostic_response(latest_reconciliation) if latest_reconciliation else None
            ),
            recent=[diagnostic_response(row) for row in diagnostic_rows],
        ),
    )


@router.post(
    "/payments/stripe/inspect-checkout",
    response_model=StripeCheckoutInspectionResponse,
)
async def inspect_stripe_checkout(
    body: StripeCheckoutInspectionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeCheckoutInspectionResponse:
    """Read-only operator inspection of a Stripe Checkout Session."""
    require_recent_auth(context, settings)
    config = await resolve_stripe_config(settings, db)
    if not config.configured or not config.secret_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Billing is not available.")
    try:
        session = await call_stripe(
            lambda: stripe.checkout.Session.retrieve(
                body.session_id,
                expand=["subscription", "customer"],
                api_key=config.secret_key,
            )
        )
    except (StripeUnavailableError, StripeRequestError) as exc:
        await log.aerror(
            "stripe_checkout_inspection_failed", session_id=body.session_id, detail=str(exc)
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Could not inspect that Checkout Session right now.",
        ) from None

    subscription = session.get("subscription")
    subscription_id = _stripe_id(subscription)
    customer_id = _stripe_id(session.get("customer"))
    price_id = None
    subscription_status = None
    if isinstance(subscription, dict):
        subscription_status = subscription.get("status")
        items = (subscription.get("items") or {}).get("data") or []
        if items:
            price_id = (items[0].get("price") or {}).get("id")
    elif subscription_id:
        try:
            stripe_subscription = await call_stripe(
                lambda: stripe.Subscription.retrieve(subscription_id, api_key=config.secret_key)
            )
        except (StripeUnavailableError, StripeRequestError) as exc:
            await log.aerror(
                "stripe_checkout_inspection_subscription_failed",
                session_id=body.session_id,
                subscription_id=subscription_id,
                detail=str(exc),
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Could not inspect the Checkout subscription right now.",
            ) from None
        subscription_status = stripe_subscription.get("status")
        items = (stripe_subscription.get("items") or {}).get("data") or []
        if items:
            price_id = (items[0].get("price") or {}).get("id")
    configured_prices = {
        config.family_monthly_price_id,
        config.family_annual_price_id,
        config.ultimate_monthly_price_id,
        config.ultimate_annual_price_id,
    }
    metadata_group = (session.get("metadata") or {}).get("mykhaya_group_id")
    reference_group = session.get("client_reference_id")
    home_reference = "matches" if metadata_group or reference_group else "missing"
    if metadata_group and reference_group and str(metadata_group) != str(reference_group):
        home_reference = "mismatch"
    platform_audit(
        db,
        request,
        context,
        "stripe.checkout_inspected",
        "stripe_settings",
        reason=body.reason,
        new={"checkout_session_id": body.session_id, "home_reference": home_reference},
    )
    await db.commit()
    return StripeCheckoutInspectionResponse(
        session_exists=True,
        status=session.get("status"),
        payment_status=session.get("payment_status"),
        mode=session.get("mode"),
        home_reference=home_reference,
        customer_id=customer_id,
        subscription_id=subscription_id,
        price_id=price_id,
        configured_price_matched=price_id in configured_prices,
        subscription_status=subscription_status,
    )


@router.put("/payments/stripe/settings")
async def update_stripe_settings(
    body: StripeSettingsUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    row = await _get_stripe_settings_row(db)
    previous_mode = row.mode.value if row else None
    was_enabled = row.enabled if row else False
    was_acquisition_enabled = row.acquisition_enabled if row else False
    if row is None:
        row = PlatformStripeSettings()
        db.add(row)

    new_mode = StripeMode(body.mode)
    if (body.family_signups_enabled or body.ultimate_signups_enabled) and not body.enabled:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Enable the Stripe integration before allowing new subscriptions.",
        )
    if body.enabled and (body.family_signups_enabled or body.ultimate_signups_enabled):
        active_publishable = (
            body.test_publishable_key if body.mode == "test" else body.live_publishable_key
        )
        active_monthly = (
            body.test_family_monthly_price_id
            if body.mode == "test"
            else body.live_family_monthly_price_id
        )
        active_annual = (
            body.test_family_annual_price_id
            if body.mode == "test"
            else body.live_family_annual_price_id
        )
        active_secret_provided = bool(
            body.test_secret_key if body.mode == "test" else body.live_secret_key
        )
        active_secret_exists = bool(
            row.encrypted_test_secret_key if body.mode == "test" else row.encrypted_live_secret_key
        )
        active_webhook_provided = bool(
            body.test_webhook_secret if body.mode == "test" else body.live_webhook_secret
        )
        active_webhook_exists = bool(
            row.encrypted_test_webhook_secret
            if body.mode == "test"
            else row.encrypted_live_webhook_secret
        )
        missing = []
        if not active_publishable:
            missing.append("publishable key")
        if not (active_secret_provided or active_secret_exists):
            missing.append("secret key")
        if not (active_webhook_provided or active_webhook_exists):
            missing.append("webhook signing secret")
        if body.family_signups_enabled:
            if not active_monthly:
                missing.append("Family monthly Price ID")
            if not active_annual:
                missing.append("Family annual Price ID")
        if body.ultimate_signups_enabled:
            ultimate_monthly = (
                body.test_ultimate_monthly_price_id
                if body.mode == "test"
                else body.live_ultimate_monthly_price_id
            )
            ultimate_annual = (
                body.test_ultimate_annual_price_id
                if body.mode == "test"
                else body.live_ultimate_annual_price_id
            )
            if not ultimate_monthly:
                missing.append("Ultimate monthly Price ID")
            if not ultimate_annual:
                missing.append("Ultimate annual Price ID")
        if missing:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"{body.mode.capitalize()} mode is missing: {', '.join(missing)}.",
            )

    row.enabled = body.enabled
    row.acquisition_enabled = body.acquisition_enabled
    row.family_signups_enabled = body.family_signups_enabled
    row.ultimate_signups_enabled = body.ultimate_signups_enabled
    row.mode = new_mode
    row.test_publishable_key = body.test_publishable_key
    row.test_family_monthly_price_id = body.test_family_monthly_price_id
    row.test_family_annual_price_id = body.test_family_annual_price_id
    row.test_ultimate_monthly_price_id = body.test_ultimate_monthly_price_id
    row.test_ultimate_annual_price_id = body.test_ultimate_annual_price_id
    row.live_publishable_key = body.live_publishable_key
    row.live_family_monthly_price_id = body.live_family_monthly_price_id
    row.live_family_annual_price_id = body.live_family_annual_price_id
    row.live_ultimate_monthly_price_id = body.live_ultimate_monthly_price_id
    row.live_ultimate_annual_price_id = body.live_ultimate_annual_price_id
    row.updated_by_administrator_id = context.administrator.id

    secrets_replaced: list[str] = []
    if body.test_secret_key:
        row.encrypted_test_secret_key = encrypt_stripe_secret(settings, body.test_secret_key)
        secrets_replaced.append("stripe.test_secret_key_replaced")
    if body.test_webhook_secret:
        row.encrypted_test_webhook_secret = encrypt_stripe_secret(
            settings, body.test_webhook_secret
        )
        secrets_replaced.append("stripe.test_webhook_secret_replaced")
    if body.live_secret_key:
        row.encrypted_live_secret_key = encrypt_stripe_secret(settings, body.live_secret_key)
        secrets_replaced.append("stripe.live_secret_key_replaced")
    if body.live_webhook_secret:
        row.encrypted_live_webhook_secret = encrypt_stripe_secret(
            settings, body.live_webhook_secret
        )
        secrets_replaced.append("stripe.live_webhook_secret_replaced")

    platform_audit(
        db,
        request,
        context,
        "stripe.settings_changed",
        "stripe_settings",
        reason=body.reason,
        new={
            "enabled": row.enabled,
            "acquisition_enabled": row.acquisition_enabled,
            "mode": row.mode.value,
            "test_publishable_key": row.test_publishable_key,
            "test_family_monthly_price_id": row.test_family_monthly_price_id,
            "test_family_annual_price_id": row.test_family_annual_price_id,
            "test_ultimate_monthly_price_id": row.test_ultimate_monthly_price_id,
            "test_ultimate_annual_price_id": row.test_ultimate_annual_price_id,
            "live_publishable_key": row.live_publishable_key,
            "live_family_monthly_price_id": row.live_family_monthly_price_id,
            "live_family_annual_price_id": row.live_family_annual_price_id,
            "live_ultimate_monthly_price_id": row.live_ultimate_monthly_price_id,
            "live_ultimate_annual_price_id": row.live_ultimate_annual_price_id,
        },
    )
    if previous_mode is not None and previous_mode != row.mode.value:
        platform_audit(
            db,
            request,
            context,
            "stripe.mode_changed",
            "stripe_settings",
            reason=body.reason,
            previous={"mode": previous_mode},
            new={"mode": row.mode.value},
        )
    for action in secrets_replaced:
        # Action only — never the secret value itself, per
        # docs/security/logging-and-monitoring.md.
        platform_audit(db, request, context, action, "stripe_settings", reason=body.reason)
    if was_enabled != row.enabled:
        platform_audit(
            db,
            request,
            context,
            "stripe.enabled" if row.enabled else "stripe.disabled",
            "stripe_settings",
            reason=body.reason,
        )
    if was_acquisition_enabled != row.acquisition_enabled:
        platform_audit(
            db,
            request,
            context,
            (
                "stripe.acquisition_enabled"
                if row.acquisition_enabled
                else "stripe.acquisition_disabled"
            ),
            "stripe_settings",
            reason=body.reason,
            previous={"acquisition_enabled": was_acquisition_enabled},
            new={"acquisition_enabled": row.acquisition_enabled},
        )

    await db.commit()
    return {"message": "Stripe settings saved."}


@router.post("/payments/stripe/settings/clear-secret")
async def clear_stripe_secret(
    body: StripeSecretClearRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    require_recent_auth(context, settings)
    row = await _get_stripe_settings_row(db)
    column = {
        "test_secret_key": "encrypted_test_secret_key",
        "test_webhook_secret": "encrypted_test_webhook_secret",
        "live_secret_key": "encrypted_live_secret_key",
        "live_webhook_secret": "encrypted_live_webhook_secret",
    }[body.field]
    if row is None or not getattr(row, column):
        raise HTTPException(status.HTTP_409_CONFLICT, "No stored value to clear.")
    setattr(row, column, None)
    row.updated_by_administrator_id = context.administrator.id
    platform_audit(
        db, request, context, f"stripe.{body.field}_removed", "stripe_settings", reason=body.reason
    )
    await db.commit()
    return {"message": "Stored Stripe credential cleared."}


@router.post("/payments/stripe/test-connection", response_model=StripeTestConnectionResponse)
async def test_stripe_connection(
    body: StripeTestConnectionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StripeTestConnectionResponse:
    """A single safe, read-only Stripe API call (account retrieval) against the
    currently effective configuration — never creates a charge, customer or
    subscription. See docs/security/platform-administration-security.md#stripe-settings."""
    require_recent_auth(context, settings)
    await enforce_rate_limit(request, settings, "platform-stripe-test-connection", 3, 300)
    config = await resolve_stripe_config(settings, db)
    if not config.configured or not config.secret_key:
        result, detail = (
            "configuration_incomplete",
            config.incomplete_reason or "Stripe is not configured.",
        )
    else:
        try:
            await call_stripe(lambda: stripe.Account.retrieve(api_key=config.secret_key))
        except StripeUnavailableError as exc:
            # call_stripe already classifies stripe.AuthenticationError as
            # StripeUnavailableError (a configuration problem, not a per-request
            # one) — re-derive the more specific "authentication_failed" result
            # here so the admin gets a useful diagnostic rather than a generic
            # "unavailable", without ever inspecting/logging exc's raw detail.
            is_auth_failure = isinstance(exc.__cause__, stripe.AuthenticationError)
            result = "authentication_failed" if is_auth_failure else "stripe_unavailable"
            detail = (
                "Stripe rejected the secret key for this mode."
                if is_auth_failure
                else "Stripe could not be reached. Try again shortly."
            )
        except StripeRequestError:
            result, detail = "stripe_unavailable", "Stripe returned an unexpected error."
        except Exception:
            result, detail = "network_failure", "A network error prevented reaching Stripe."
        else:
            result, detail = "connected", "Stripe connection succeeded."

    platform_audit(
        db,
        request,
        context,
        "stripe.connection_test",
        "stripe_settings",
        reason=body.reason,
        new={"result": result, "mode": config.mode},
        outcome="succeeded" if result == "connected" else "failure",
        failure_category=result if result != "connected" else None,
    )
    await db.commit()
    return StripeTestConnectionResponse(result=result, detail=detail, mode=config.mode)


def _template_response(
    template_type: str,
    override: NotificationTemplate | None,
    updated_by_name: str | None = None,
) -> NotificationTemplateResponse:
    default = TEMPLATES[template_type]
    is_override = override is not None
    return NotificationTemplateResponse(
        template_type=template_type,
        module=default.module,
        channel=default.channel.value,
        description=default.description,
        allowed_variables=sorted(default.allowed_variables),
        required_variables=sorted(default.required_variables),
        default_subject=default.subject,
        default_body=default.body,
        subject=(override.subject if override and override.subject else default.subject),
        body=(override.body_text if override and override.body_text else default.body),
        is_override=is_override,
        enabled=override.enabled if override else True,
        disableable=default.disableable,
        security_critical=default.security_critical,
        deliverable=default.deliverable,
        is_stale=bool(override and override.based_on_default_version < DEFAULT_TEMPLATE_VERSION),
        updated_at=override.updated_at if override else None,
        updated_by=updated_by_name,
    )


async def _administrator_names(
    db: AsyncSession, administrator_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not administrator_ids:
        return {}
    rows = (
        await db.scalars(
            select(PlatformAdministrator).where(PlatformAdministrator.id.in_(administrator_ids))
        )
    ).all()
    return {row.id: row.display_name for row in rows}


@router.get("/notification-templates")
async def list_notification_templates(
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationTemplateResponse]:
    # Every template_type is only ever stored under its own registered
    # channel (TEMPLATES[type].channel) — the (template_type, channel)
    # unique constraint means keying purely by template_type here is
    # unambiguous even across a mix of email/in-app-registered types.
    overrides = {
        row.template_type: row for row in (await db.scalars(select(NotificationTemplate))).all()
    }
    names = await _administrator_names(
        db,
        {
            row.updated_by_administrator_id
            for row in overrides.values()
            if row.updated_by_administrator_id is not None
        },
    )

    def _updated_by(override: NotificationTemplate | None) -> str | None:
        if override is None or override.updated_by_administrator_id is None:
            return None
        return names.get(override.updated_by_administrator_id)

    return [
        _template_response(
            template_type,
            overrides.get(template_type),
            _updated_by(overrides.get(template_type)),
        )
        for template_type in sorted(TEMPLATES)
    ]


@router.get("/notification-templates/{template_type}")
async def get_notification_template(
    template_type: str,
    _: PlatformContext = Depends(require_roles(*SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> NotificationTemplateResponse:
    default = TEMPLATES.get(template_type)
    if default is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template does not exist.")
    override = await get_override(db, template_type, default.channel)
    updated_by = None
    if override and override.updated_by_administrator_id:
        names = await _administrator_names(db, {override.updated_by_administrator_id})
        updated_by = names.get(override.updated_by_administrator_id)
    return _template_response(template_type, override, updated_by)


@router.put("/notification-templates/{template_type}")
async def update_notification_template(
    template_type: str,
    body: NotificationTemplateUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> NotificationTemplateResponse:
    require_recent_auth(context, settings)
    default = TEMPLATES.get(template_type)
    if default is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template does not exist.")
    try:
        validate_override_text(body.subject, default.allowed_variables)
        validate_override_text(body.body, default.allowed_variables)
    except UnknownTemplateVariable as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Unknown template variable: {{{{{exc}}}}}. Allowed: "
            f"{', '.join(sorted(default.allowed_variables))}.",
        ) from exc
    try:
        validate_required_variables(body.subject, body.body, default.required_variables)
    except MissingRequiredTemplateVariable as exc:
        placeholders = ", ".join(f"{{{{{name}}}}}" for name in exc.missing)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Template must include required placeholder(s): {placeholders}.",
        ) from exc
    # Some templates (account security, mandatory household/calendar-share
    # invitations) must always reach their recipient — see
    # TemplateDefault.disableable and notifications.engine.MANDATORY_EMAIL_TYPES.
    # Enforced here, not just hidden in the UI: a request that slips past a
    # stale/tampered frontend must still be rejected.
    if not default.disableable and not body.enabled:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "This notification is required and cannot be disabled.",
        )

    override = await get_override(db, template_type, default.channel)
    if override is None:
        override = NotificationTemplate(template_type=template_type, channel=default.channel)
        db.add(override)
    else:
        db.add(
            NotificationTemplateRevision(
                template_id=override.id,
                subject=override.subject,
                body_text=override.body_text,
                body_html=override.body_html,
                replaced_by_administrator_id=context.administrator.id,
            )
        )
    override.subject = body.subject
    override.body_text = body.body
    override.enabled = body.enabled
    override.based_on_default_version = DEFAULT_TEMPLATE_VERSION
    override.updated_by_administrator_id = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        "notification_template.updated",
        "notification_template",
        reason=body.reason,
        new={"template_type": template_type, "enabled": body.enabled},
    )
    await db.commit()
    await db.refresh(override)
    return _template_response(template_type, override)


@router.delete("/notification-templates/{template_type}")
async def reset_notification_template(
    template_type: str,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> NotificationTemplateResponse:
    require_recent_auth(context, settings)
    default = TEMPLATES.get(template_type)
    if default is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template does not exist.")
    override = await get_override(db, template_type, default.channel)
    if override is not None:
        await db.delete(override)
        platform_audit(
            db,
            request,
            context,
            "notification_template.reset",
            "notification_template",
            reason="Reset to built-in default.",
            new={"template_type": template_type},
        )
        await db.commit()
    return _template_response(template_type, None)


@router.post("/notification-templates/reset-all")
async def reset_all_notification_templates(
    body: NotificationTemplateResetAllRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[NotificationTemplateResponse]:
    """Restores every notification template to its built-in default —
    deletes every override row (their revisions cascade with them). The
    explicit `confirmed: true` requirement (SensitiveActionRequest) is the
    "explicit confirmation" the bulk reset action needs; the frontend also
    asks a second time via a confirmation dialog before ever sending this."""
    require_recent_auth(context, settings)
    overrides = (await db.scalars(select(NotificationTemplate))).all()
    reset_count = len(overrides)
    for override in overrides:
        await db.delete(override)
    platform_audit(
        db,
        request,
        context,
        "notification_template.reset_all",
        "notification_template",
        reason=body.reason,
        new={"reset_count": reset_count},
    )
    await db.commit()
    return [_template_response(template_type, None) for template_type in sorted(TEMPLATES)]


@router.post("/notification-templates/{template_type}/preview")
async def preview_notification_template(
    template_type: str,
    body: NotificationTemplatePreviewRequest,
    _: PlatformContext = Depends(require_roles(*OPERATORS)),
) -> NotificationTemplatePreviewResponse:
    default = TEMPLATES.get(template_type)
    if default is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template does not exist.")
    sample = SAMPLE_VARIABLES[template_type]
    try:
        subject = substitute(body.subject, sample, default.allowed_variables)
        rendered_body = substitute(body.body, sample, default.allowed_variables)
    except UnknownTemplateVariable as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Unknown template variable: {{{{{exc}}}}}. Allowed: "
            f"{', '.join(sorted(default.allowed_variables))}.",
        ) from exc
    return NotificationTemplatePreviewResponse(subject=subject, body=rendered_body)


@router.post("/notification-templates/{template_type}/test")
async def test_notification_template(
    template_type: str,
    body: NotificationTemplateTestRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    require_recent_auth(context, settings)
    if template_type not in TEMPLATES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template does not exist.")
    if not TEMPLATES[template_type].deliverable:
        # Wording shown inside the app (the seasonal theme welcome) is never
        # sent anywhere, not even as a test email. Preview shows it instead.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This wording is shown inside MyKhaya and is never sent. Use Preview instead.",
        )
    await enforce_rate_limit(request, settings, "platform-test-template", 3, 300)
    config = await resolve_smtp_config(settings, db)
    if not config.configured:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is not configured.")
    subject, message, html = await render_notification_email(
        db, settings, template_type, SAMPLE_VARIABLES[template_type]
    )
    try:
        await asyncio.to_thread(send_email, config, str(body.recipient), subject, message, html)
    except Exception as exc:
        platform_audit(
            db,
            request,
            context,
            "notification_template.test_failed",
            "notification_template",
            reason=body.reason,
            new={"template_type": template_type},
            outcome="failure",
        )
        await db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The test send failed.") from exc
    platform_audit(
        db,
        request,
        context,
        "notification_template.test_sent",
        "notification_template",
        reason=body.reason,
        new={"template_type": template_type},
    )
    await db.commit()
    return {"message": "Test email sent."}


@router.post("/notification-templates/{template_type}/test-send")
async def test_send_notification(
    template_type: str,
    body: NotificationTemplateTestSendRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Test Centre: renders the template's real current wording (override if
    one exists, else the built-in default) against sample data and sends it
    to a real MyKhaya user the administrator picks, through the same
    delivery pipeline (notify()/email) production notifications use —
    distinct from /test above, which targets an arbitrary email address to
    check SMTP configuration rather than a specific user's experience.

    A test send never triggers a genuine account/security effect (no real
    verification/reset/invitation is created) and is clearly marked "[Test]"
    so it can never be mistaken for the real thing."""
    require_recent_auth(context, settings)
    default = TEMPLATES.get(template_type)
    if default is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That template does not exist.")
    if not default.deliverable:
        # Wording shown inside the app (the seasonal theme welcome) is never
        # sent anywhere, not even as a test. Preview shows it instead.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This wording is shown inside MyKhaya and is never sent. Use Preview instead.",
        )
    await enforce_rate_limit(request, settings, "platform-test-template", 3, 300)
    target_user = await db.get(User, body.recipient_user_id)
    if target_user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That user could not be found.")

    try:
        if default.channel == NotificationChannel.email:
            if not target_user.email:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY, "That user has no email address."
                )
            config = await resolve_smtp_config(settings, db)
            if not config.configured:
                raise HTTPException(status.HTTP_409_CONFLICT, "Email is not configured.")
            subject, message, html = await render_notification_email(
                db, settings, template_type, SAMPLE_VARIABLES[template_type]
            )
            await asyncio.to_thread(
                send_email, config, target_user.email, f"[Test] {subject}", message, html
            )
        else:
            subject, message = await render_notification(
                db, template_type, SAMPLE_VARIABLES[template_type]
            )
            # A dedicated, non-gated type (never in PREFERENCE_GATES/
            # MANDATORY_EMAIL_TYPES) — respects the target's real in-app/push
            # channel toggles (the actual pipeline), but is never itself
            # subject to a category opt-out, and allow_email=False keeps a
            # channel test from also firing an unrelated email.
            await notify(
                db,
                settings=settings,
                recipient_user_id=target_user.id,
                notification_type="platform_test_notification",
                title=f"[Test] {subject}",
                body=message,
                idempotency_key=f"platform_test:{template_type}:{uuid.uuid4()}",
                allow_email=False,
            )
    except HTTPException:
        raise
    except Exception as exc:
        platform_audit(
            db,
            request,
            context,
            "notification_template.test_failed",
            "notification_template",
            reason=body.reason,
            new={"template_type": template_type, "channel": default.channel.value},
            outcome="failure",
        )
        await db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The test send failed.") from exc

    platform_audit(
        db,
        request,
        context,
        "notification_template.test_sent",
        "notification_template",
        reason=body.reason,
        new={"template_type": template_type, "channel": default.channel.value},
    )
    await db.commit()
    return {
        "message": f"Test {default.channel.value} notification sent to {target_user.display_name}."
    }


async def _incident_services_and_updates(
    db: AsyncSession, incident_ids: list[uuid.UUID]
) -> tuple[
    dict[uuid.UUID, list[StatusIncidentService]], dict[uuid.UUID, list[StatusIncidentUpdate]]
]:
    services: dict[uuid.UUID, list[StatusIncidentService]] = {row_id: [] for row_id in incident_ids}
    updates: dict[uuid.UUID, list[StatusIncidentUpdate]] = {row_id: [] for row_id in incident_ids}
    if not incident_ids:
        return services, updates
    for service_row in await db.scalars(
        select(StatusIncidentService).where(StatusIncidentService.incident_id.in_(incident_ids))
    ):
        services[service_row.incident_id].append(service_row)
    for update_row in await db.scalars(
        select(StatusIncidentUpdate)
        .where(StatusIncidentUpdate.incident_id.in_(incident_ids))
        .order_by(StatusIncidentUpdate.occurred_at)
    ):
        updates[update_row.incident_id].append(update_row)
    return services, updates


def _incident_list_item(
    row: PublicIncident, services: list[StatusIncidentService], updates: list[StatusIncidentUpdate]
) -> dict[str, Any]:
    latest = updates[-1] if updates else None
    return {
        "id": row.id,
        "title": row.title,
        "lifecycle_state": row.lifecycle_state,
        "services": [{"service": entry.service, "impact": entry.impact} for entry in services],
        "starts_at": row.starts_at,
        "resolved_at": row.resolved_at,
        "latest_update_message": latest.message if latest else row.message,
        "latest_update_at": latest.occurred_at if latest else row.starts_at,
        "source": row.source,
    }


@router.get("/incidents")
async def incidents(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    rows = (
        await db.scalars(
            select(PublicIncident).order_by(PublicIncident.starts_at.desc()).limit(100)
        )
    ).all()
    services_by_incident, updates_by_incident = await _incident_services_and_updates(
        db, [row.id for row in rows]
    )
    # The exact public view (monitoring + incidents + overrides), so PCC never
    # disagrees with status.mykhaya.app about what customers are being shown.
    snapshot = await compute_status_snapshot(db)
    return {
        "overall": snapshot.overall,
        "overall_message": snapshot.overall_message,
        "monitoring_active": snapshot.monitoring_active,
        "services": [
            {"key": item.key, "name": item.name, "state": item.state, "confidence": item.confidence}
            for item in snapshot.services
        ],
        "external_services": [
            {"key": item.key, "name": item.name, "state": item.state, "confidence": item.confidence}
            for item in snapshot.external_services
        ],
        "incidents": [
            _incident_list_item(row, services_by_incident[row.id], updates_by_incident[row.id])
            for row in rows
        ],
    }


@router.get("/incidents/{incident_id}")
async def incident_detail(
    incident_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await db.get(PublicIncident, incident_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That incident could not be found.")
    services_by_incident, updates_by_incident = await _incident_services_and_updates(db, [row.id])
    updates = updates_by_incident[row.id]
    authors = (
        {
            admin.id: admin.display_name
            for admin in await db.scalars(
                select(PlatformAdministrator).where(
                    PlatformAdministrator.id.in_(
                        {update.created_by for update in updates if update.created_by is not None}
                    )
                )
            )
        }
        if updates
        else {}
    )
    return {
        "id": row.id,
        "title": row.title,
        "lifecycle_state": row.lifecycle_state,
        "services": [
            {"service": entry.service, "impact": entry.impact}
            for entry in services_by_incident[row.id]
        ],
        "starts_at": row.starts_at,
        "resolved_at": row.resolved_at,
        "internal_notes": row.internal_notes,
        "created_at": row.created_at,
        "source": row.source,
        "updates": [
            {
                "id": update.id,
                "lifecycle_state": update.lifecycle_state,
                "message": update.message,
                "occurred_at": update.occurred_at,
                # None for an update written by automated monitoring.
                "created_by_display_name": authors.get(update.created_by)
                if update.created_by is not None
                else "Automated monitoring",
                "created_at": update.created_at,
            }
            for update in updates
        ],
    }


@router.post("/incidents", status_code=status.HTTP_201_CREATED)
async def create_incident(
    body: IncidentCreate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    starts_at = body.starts_at or datetime.now(UTC)
    # The legacy single-service `service`/`state` columns are populated from
    # the first affected service purely so any code still reading them
    # (e.g. an older PCC build mid-deploy) sees a sane value — the real,
    # authoritative multi-service data lives in StatusIncidentService.
    primary = body.services[0]
    row = PublicIncident(
        title=body.title.strip(),
        message=body.message.strip(),
        service=primary.service,
        state=primary.impact,
        lifecycle_state=body.lifecycle_state,
        starts_at=starts_at,
        resolved_at=starts_at if body.lifecycle_state == IncidentLifecycleState.resolved else None,
        internal_notes=body.internal_notes.strip() if body.internal_notes else None,
        created_by=context.administrator.id,
    )
    db.add(row)
    await db.flush()
    for entry in body.services:
        db.add(
            StatusIncidentService(incident_id=row.id, service=entry.service, impact=entry.impact)
        )
    db.add(
        StatusIncidentUpdate(
            incident_id=row.id,
            lifecycle_state=body.lifecycle_state,
            message=row.message,
            occurred_at=starts_at,
            created_by=context.administrator.id,
        )
    )
    platform_audit(
        db,
        request,
        context,
        "status.incident_created",
        "incident",
        row.id,
        reason=body.reason,
        new={
            "title": row.title,
            "lifecycle_state": row.lifecycle_state.value,
            "services": [
                {"service": entry.service, "impact": entry.impact.value} for entry in body.services
            ],
        },
    )
    await db.commit()
    return {"id": row.id, "title": row.title, "lifecycle_state": row.lifecycle_state}


@router.post("/incidents/{incident_id}/resolve")
async def resolve_incident(
    incident_id: uuid.UUID,
    body: IncidentResolveCreate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    row = await db.get(PublicIncident, incident_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That incident could not be found.")
    if row.lifecycle_state == IncidentLifecycleState.resolved or row.resolved_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "That incident is already resolved.")
    resolved_at = body.resolved_at or datetime.now(UTC)
    if resolved_at.tzinfo is None:
        resolved_at = resolved_at.replace(tzinfo=UTC)
    if resolved_at < row.starts_at:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Resolved time cannot precede start time."
        )
    previous = {"lifecycle_state": row.lifecycle_state.value, "resolved": False}
    row.lifecycle_state = IncidentLifecycleState.resolved
    row.resolved_at = resolved_at
    db.add(
        StatusIncidentUpdate(
            incident_id=row.id,
            lifecycle_state=IncidentLifecycleState.resolved,
            message=body.message.strip(),
            occurred_at=resolved_at,
            created_by=context.administrator.id,
        )
    )
    platform_audit(
        db,
        request,
        context,
        "status.incident_resolved",
        "incident",
        row.id,
        reason=body.reason,
        previous=previous,
        new={"title": row.title, "resolved_at": resolved_at.isoformat()},
    )
    await db.commit()
    return {"id": row.id, "lifecycle_state": row.lifecycle_state, "resolved_at": row.resolved_at}


# Home Migration is a control-plane capability, not a consumer feature. The
# named helper makes the permission boundary explicit while retaining the
# existing owner/administrator role model.
HOME_MIGRATION_ROLES = (PlatformRole.owner, PlatformRole.administrator)


async def _home_migration_guard(db: AsyncSession, settings: Settings) -> None:
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == "home_migration_enabled")
    )
    if not migration_enabled(row.value if row else None):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Home Migration is disabled. Enable it in PCC Settings before continuing.",
        )


def _home_migration_environment(settings: Settings, expected: str) -> None:
    if settings.environment != expected:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Home Migration {expected} operations are available only in {expected}.",
        )


def _package_public(row: dict[str, Any]) -> dict[str, Any]:
    report = row.get("completed_report") or {}
    return {
        "id": str(row["id"]),
        "migration_id": str(row["migration_id"]),
        "package_checksum": row["package_checksum"],
        "summary": row["summary"],
        "status": row["status"],
        "dry_run_checksum": row.get("dry_run_checksum"),
        "dry_run_report": row.get("dry_run_report"),
        "completed_report": row.get("completed_report"),
        "completed_at": row.get("completed_at"),
        "created_at": row.get("created_at"),
        "failure_category": report.get("failure_category")
        if isinstance(report, dict) and report.get("status") == "FAILED"
        else None,
    }


async def _record_migration_failure(
    db: AsyncSession,
    request: Request,
    context: PlatformContext,
    row: dict[str, Any],
    *,
    category: str,
    message: str,
    diagnostics: dict[str, str] | None = None,
) -> None:
    """Persist a safe failure report after the import transaction rolled back."""
    report = {
        "status": "FAILED",
        "failure_category": category,
        "message": message,
        "diagnostics": diagnostics or {},
    }
    await db.execute(
        PACKAGE_STORE.update()
        .where(PACKAGE_STORE.c.id == row["id"])
        .values(completed_report=report, status=MIGRATION_STATUS_FAILED)
    )
    platform_audit(
        db,
        request,
        context,
        "home_migration.import_failed",
        "migration",
        row["migration_id"],
        outcome="failure",
        new={"status": MIGRATION_STATUS_FAILED, "failure_category": category},
        failure_category=category,
    )
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        log.exception(
            "home_migration.failure_report_persist_failed",
            migration_id=str(row["migration_id"]),
            failure_category=category,
        )


@router.get("/home-migration/status")
async def home_migration_status(
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    setting = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == "home_migration_enabled")
    )
    value = setting.value if setting else {}
    packages = (
        (
            await db.execute(
                select(PACKAGE_STORE).order_by(PACKAGE_STORE.c.created_at.desc()).limit(50)
            )
        )
        .mappings()
        .all()
    )
    return {
        "enabled": migration_enabled(value),
        "enabled_at": value.get("enabled_at"),
        "environment": settings.environment,
        "packages": [_package_public(dict(row)) for row in packages],
        "operator": str(context.administrator.id),
    }


@router.get("/home-migration/homes")
async def home_migration_homes(
    q: str = Query(default="", max_length=100),
    _: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[dict[str, Any]]:
    _home_migration_environment(settings, "development")
    await _home_migration_guard(db, settings)
    count_query = (
        select(Membership.group_id, func.count().label("member_count"))
        .where(Membership.removed_at.is_(None))
        .group_by(Membership.group_id)
        .subquery()
    )
    query = (
        select(Group, func.coalesce(count_query.c.member_count, 0))
        .outerjoin(count_query, count_query.c.group_id == Group.id)
        .where(Group.is_active.is_(True), Group.archived_at.is_(None))
        .order_by(Group.name)
        .limit(50)
    )
    if q.strip():
        query = query.where(Group.name.ilike(f"%{q.strip()}%"))
    return [
        {"id": str(home.id), "name": home.name, "member_count": count}
        for home, count in (await db.execute(query)).all()
    ]


async def _export_package(home_id: uuid.UUID, settings: Settings) -> dict[str, Any]:
    path = Path(tempfile.gettempdir()) / f"mykhaya-home-export-{uuid.uuid4()}.json"
    try:
        await export_home(home_id, path, settings)
        return cast(
            dict[str, Any], json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
        )
    finally:
        await asyncio.to_thread(path.unlink, missing_ok=True)


@router.post("/home-migration/preview-export")
async def home_migration_preview_export(
    body: HomeMigrationHomeRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    _home_migration_environment(settings, "development")
    await _home_migration_guard(db, settings)
    try:
        package = await _export_package(body.home_id, settings)
    except MigrationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    summary = package_summary(package)
    platform_audit(
        db, request, context, "home_migration.export_previewed", "home", body.home_id, new=summary
    )
    await db.commit()
    return summary


@router.post("/home-migration/export")
async def home_migration_export(
    body: HomeMigrationHomeRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    _home_migration_environment(settings, "development")
    await _home_migration_guard(db, settings)
    require_recent_auth(context, settings)
    try:
        package = await _export_package(body.home_id, settings)
        row = await store_package(db, settings, package, created_by=context.administrator.id)
    except MigrationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    platform_audit(
        db,
        request,
        context,
        "home_migration.package_exported",
        "home",
        body.home_id,
        new=package_summary(package),
    )
    await db.commit()
    return _package_public(row)


@router.post("/home-migration/upload")
async def home_migration_upload(
    request: Request,
    package: UploadFile = File(...),
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    _home_migration_environment(settings, "production")
    await _home_migration_guard(db, settings)
    raw = await package.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Migration package is too large. Maximum supported size is "
            f"{MAX_FILE_BYTES // (1024 * 1024)} MiB.",
        )
    try:
        candidate = json.loads(raw)
        if not isinstance(candidate, dict):
            raise MigrationError("The migration package has an invalid shape.")
        row = await store_package(db, settings, candidate, created_by=context.administrator.id)
    except IntegrityError as exc:
        category, message, diagnostics = classify_integrity_error(exc, context="upload")
        log.error("home_migration.upload_integrity_failure", **diagnostics)
        raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
    except (json.JSONDecodeError, MigrationError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    platform_audit(
        db,
        request,
        context,
        "home_migration.package_uploaded",
        "migration",
        row["migration_id"],
        new=row["summary"],
    )
    await db.commit()
    return _package_public(row)


@router.post("/home-migration/dry-run")
async def home_migration_dry_run(
    body: HomeMigrationPackageRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    _home_migration_environment(settings, "production")
    await _home_migration_guard(db, settings)
    row = await get_package(db, body.package_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That migration package was not found.")
    try:
        candidate = await load_package(settings, row["storage_key"])
        report = await inspect_import(candidate, settings)
    except MigrationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    row_update = {
        "dry_run_checksum": row["package_checksum"],
        "dry_run_report": report,
        "status": report["status"],
    }
    await db.execute(
        PACKAGE_STORE.update().where(PACKAGE_STORE.c.id == body.package_id).values(**row_update)
    )
    platform_audit(
        db,
        request,
        context,
        "home_migration.dry_run_executed",
        "migration",
        row["migration_id"],
        new={"status": report["status"], "package_checksum": row["package_checksum"]},
    )
    await db.commit()
    return {**_package_public({**row, **row_update}), "report": report}


@router.post("/home-migration/import")
async def home_migration_import(
    body: HomeMigrationImportRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    _home_migration_environment(settings, "production")
    await _home_migration_guard(db, settings)
    require_recent_auth(context, settings)
    row = await get_package(db, body.package_id, for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That migration package was not found.")
    if row["status"] == MIGRATION_STATUS_COMPLETED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This migration was already completed. No changes were made.",
        )
    if row["status"] == MIGRATION_STATUS_DISCARDED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This migration package was discarded and cannot be imported.",
        )
    if row["status"] == MIGRATION_STATUS_IMPORTING:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This migration is already being imported by another operator.",
        )
    if body.confirmation != str(row["migration_id"]):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Type the migration ID exactly to confirm the import.",
        )
    if (
        row["dry_run_checksum"] != row["package_checksum"]
        or not row["dry_run_report"]
        or row["dry_run_report"].get("status") != "READY_TO_IMPORT"
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A successful dry-run for this exact package is required.",
        )
    row_update = {"status": MIGRATION_STATUS_IMPORTING, "completed_report": None}
    await db.execute(
        PACKAGE_STORE.update().where(PACKAGE_STORE.c.id == body.package_id).values(**row_update)
    )
    platform_audit(
        db,
        request,
        context,
        "home_migration.import_attempted",
        "migration",
        row["migration_id"],
        new={"package_checksum": row["package_checksum"], "target_environment": "production"},
    )
    await db.commit()
    try:
        candidate = await load_package(settings, row["storage_key"])
        # Bind the import to the exact bytes that passed the dry-run. The
        # embedded integrity field protects the package from accidental
        # corruption; this independent comparison protects the PCC workflow
        # from a package being replaced after dry-run.
        if package_checksum(candidate) != row["package_checksum"]:
            raise MigrationError("The migration package changed after dry-run.")
        report = await import_home(
            candidate, settings, dry_run=False, target_environment="production", confirm=True
        )
    except MigrationReplayError as exc:
        await _record_migration_failure(
            db,
            request,
            context,
            row,
            category="duplicate_or_concurrent_import",
            message=str(exc),
        )
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except IntegrityError as exc:
        category, message, diagnostics = classify_integrity_error(exc, context="import")
        log.error(
            "home_migration.import_integrity_failure",
            migration_id=str(row["migration_id"]),
            **diagnostics,
        )
        await _record_migration_failure(
            db,
            request,
            context,
            row,
            category=category,
            message=message,
            diagnostics=diagnostics,
        )
        raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
    except MigrationError as exc:
        failure_category = type(exc).__name__
        await _record_migration_failure(
            db,
            request,
            context,
            row,
            category=failure_category,
            message=str(exc),
        )
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except Exception as exc:
        log.exception(
            "home_migration.import_unexpected_failure",
            migration_id=str(row["migration_id"]),
            failure_category="unexpected_import_failure",
        )
        message = (
            "The migration failed unexpectedly. Review protected migration diagnostics "
            "before retrying."
        )
        await _record_migration_failure(
            db,
            request,
            context,
            row,
            category="unexpected_import_failure",
            message=message,
        )
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, message) from exc
    await db.execute(
        PACKAGE_STORE.update()
        .where(PACKAGE_STORE.c.id == body.package_id)
        .values(completed_report=report, status="completed", completed_at=datetime.now(UTC))
    )
    platform_audit(
        db,
        request,
        context,
        "home_migration.import_completed",
        "migration",
        row["migration_id"],
        new={"package_checksum": row["package_checksum"], "target_environment": "production"},
    )
    await db.commit()
    # The import no longer needs the package bytes; remove the plaintext copy
    # now rather than waiting for the TTL purge. The row, checksum and
    # reports remain as the audit trail.
    await discard_package_file(settings, row["storage_key"])
    return {"report": report, "status": "completed"}


@router.delete("/home-migration/packages/{package_id}")
async def home_migration_discard(
    package_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Discard an abandoned package without deleting its audit identity."""
    _home_migration_environment(settings, "production")
    await _home_migration_guard(db, settings)
    require_recent_auth(context, settings)
    row = await get_package(db, package_id, for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That migration package was not found.")
    if row["status"] == MIGRATION_STATUS_COMPLETED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Completed migrations cannot be discarded.")
    if row["status"] == MIGRATION_STATUS_IMPORTING:
        raise HTTPException(status.HTTP_409_CONFLICT, "An active import cannot be discarded.")
    if row["status"] == MIGRATION_STATUS_DISCARDED:
        return _package_public(row)
    ledger_row = (
        (
            await db.execute(
                select(LEDGER).where(
                    (LEDGER.c.migration_id == row["migration_id"])
                    | (LEDGER.c.source_home_id == row["source_home_id"])
                )
            )
        )
        .mappings()
        .first()
    )
    if ledger_row is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This migration has committed destination data and cannot be discarded.",
        )
    await db.execute(
        PACKAGE_STORE.update()
        .where(PACKAGE_STORE.c.id == package_id)
        .values(status=MIGRATION_STATUS_DISCARDED)
    )
    row["status"] = MIGRATION_STATUS_DISCARDED
    platform_audit(
        db,
        request,
        context,
        "home_migration.package_discarded",
        "migration",
        row["migration_id"],
        reason=body.reason,
        new={"status": MIGRATION_STATUS_DISCARDED, "package_checksum": row["package_checksum"]},
    )
    await db.commit()
    cleanup_ok = await discard_package_file(settings, row["storage_key"])
    if not cleanup_ok:
        row["completed_report"] = {
            "status": "DISCARDED",
            "cleanup": "PENDING",
            "message": (
                "The package identity was discarded, but its retained file needs operator cleanup."
            ),
        }
        await db.execute(
            PACKAGE_STORE.update()
            .where(PACKAGE_STORE.c.id == package_id)
            .values(completed_report=row["completed_report"])
        )
        platform_audit(
            db,
            request,
            context,
            "home_migration.package_discard_cleanup_failed",
            "migration",
            row["migration_id"],
            outcome="failure",
            failure_category="package_file_cleanup_failed",
        )
        await db.commit()
    else:
        row["completed_report"] = {"status": "DISCARDED", "cleanup": "removed"}
    return _package_public(row)


@router.get("/home-migration/packages/{package_id}/download")
async def home_migration_download(
    package_id: uuid.UUID,
    request: Request,
    context: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """The package is a complete plaintext copy of a Home, so downloading it
    gets the same gates as creating it: development-only (the export side of
    the dev → production transfer), Home Migration enabled, recent
    re-authentication, and an audit record. The audit carries the checksum
    only, never package content."""
    _home_migration_environment(settings, "development")
    await _home_migration_guard(db, settings)
    require_recent_auth(context, settings)
    row = await get_package(db, package_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That migration package was not found.")
    path = storage_path(settings, row["storage_key"])
    if not path.is_file():
        raise HTTPException(status.HTTP_410_GONE, "That migration package is no longer available.")
    platform_audit(
        db,
        request,
        context,
        "home_migration.package_downloaded",
        "migration",
        row["migration_id"],
        new={"package_checksum": row["package_checksum"]},
    )
    await db.commit()
    return FileResponse(
        path,
        media_type="application/json",
        filename=f"home-migration-{row['migration_id']}.json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/home-migration/packages/{package_id}/report")
async def home_migration_report(
    package_id: uuid.UUID,
    _: PlatformContext = Depends(require_roles(*HOME_MIGRATION_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await get_package(db, package_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That migration package was not found.")
    return {
        "migration_id": str(row["migration_id"]),
        "package_checksum": row["package_checksum"],
        "summary": row["summary"],
        "dry_run_report": row["dry_run_report"],
        "completed_report": row["completed_report"],
        "status": row["status"],
    }


@router.delete("/incidents/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_incident(
    incident_id: uuid.UUID,
    body: IncidentDeleteRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    require_recent_auth(context, settings)
    row = await db.get(PublicIncident, incident_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That incident could not be found.")
    services = [
        {"service": entry.service, "impact": entry.impact.value}
        for entry in await db.scalars(
            select(StatusIncidentService).where(StatusIncidentService.incident_id == row.id)
        )
    ]
    platform_audit(
        db,
        request,
        context,
        "status.incident_deleted",
        "incident",
        row.id,
        reason=body.reason,
        previous={
            "title": row.title,
            "lifecycle_state": row.lifecycle_state.value,
            "services": services,
        },
        new={"deleted_at": datetime.now(UTC).isoformat()},
    )
    await db.delete(row)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/incidents/{incident_id}/updates", status_code=status.HTTP_201_CREATED)
async def create_incident_update(
    incident_id: uuid.UUID,
    body: IncidentUpdateCreate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    row = await db.get(PublicIncident, incident_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That incident could not be found.")
    previous = {
        "lifecycle_state": row.lifecycle_state.value,
        "resolved": row.resolved_at is not None,
    }
    occurred_at = body.occurred_at or datetime.now(UTC)
    row.lifecycle_state = body.lifecycle_state
    if body.internal_notes is not None:
        row.internal_notes = body.internal_notes.strip() or None
    resolving = body.resolved or body.lifecycle_state == IncidentLifecycleState.resolved
    newly_resolved = resolving and row.resolved_at is None
    if resolving:
        row.resolved_at = row.resolved_at or datetime.now(UTC)
    else:
        row.resolved_at = None
    db.add(
        StatusIncidentUpdate(
            incident_id=row.id,
            lifecycle_state=body.lifecycle_state,
            message=body.message.strip(),
            occurred_at=occurred_at,
            created_by=context.administrator.id,
        )
    )
    for impact_entry in body.service_impacts:
        existing = await db.scalar(
            select(StatusIncidentService).where(
                StatusIncidentService.incident_id == row.id,
                StatusIncidentService.service == impact_entry.service,
            )
        )
        if existing is not None:
            existing.impact = impact_entry.impact
        else:
            db.add(
                StatusIncidentService(
                    incident_id=row.id, service=impact_entry.service, impact=impact_entry.impact
                )
            )
    # When an incident resolves, the services it affected return to their
    # appropriate current state automatically — status_aggregation only
    # ever derives a service's public state from *active* incidents (see
    # is_incident_active), so simply setting resolved_at above is what
    # takes this incident's impact out of the calculation. If another
    # active incident still affects the same service, that incident's
    # impact continues to apply — see status_aggregation.
    platform_audit(
        db,
        request,
        context,
        "status.incident_update_created",
        "incident",
        row.id,
        reason=body.reason,
        previous=previous,
        new={
            "lifecycle_state": row.lifecycle_state.value,
            "resolved": body.resolved,
            "service_impacts": [
                {"service": entry.service, "impact": entry.impact.value}
                for entry in body.service_impacts
            ],
        },
    )
    if newly_resolved:
        platform_audit(
            db,
            request,
            context,
            "status.incident_resolved",
            "incident",
            row.id,
            reason=body.reason,
            new={"resolved_at": row.resolved_at.isoformat() if row.resolved_at else None},
        )
    await db.commit()
    return {"id": row.id, "lifecycle_state": row.lifecycle_state, "resolved_at": row.resolved_at}
