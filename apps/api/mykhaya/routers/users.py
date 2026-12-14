import uuid
from datetime import UTC, datetime

import structlog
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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.avatars.processing import (
    OUTPUT_CONTENT_TYPE,
    AvatarResourceError,
    UnsupportedImageError,
    process_avatar_upload,
)
from mykhaya.avatars.storage import get_avatar_storage
from mykhaya.config import Settings, get_settings
from mykhaya.db import get_db
from mykhaya.dependencies import AuthContext, auth_context, require_adult_session
from mykhaya.entitlements import CommercialRestrictionCode, commercial_restriction_error
from mykhaya.features import platform_feature_enabled
from mykhaya.household_permissions import Capability, capabilities_for
from mykhaya.models import FeatureKey, Membership, User
from mykhaya.notifications.quiet_hours import effective_timezone
from mykhaya.notifications.templates import render_notification
from mykhaya.rate_limit import enforce_rate_limit
from mykhaya.routers.auth import user_response
from mykhaya.schemas import (
    AppearanceResponse,
    AppearanceThemeOption,
    AppearanceUpdate,
    AppearanceWelcome,
    UserBirthdayUpdate,
    UserCountryUpdate,
    UserResponse,
)
from mykhaya.themes import (
    SEASONAL_THEMES_ENTITLEMENT,
    THEMES,
    Appearance,
    ThemeSelectionError,
    appearance_for_user,
    update_user_preferences,
)

router = APIRouter(prefix="/users", tags=["users"])
log = structlog.get_logger()

AVATAR_CACHE_CONTROL = "public, max-age=31536000, immutable"


def _avatar_filename() -> str:
    # Server-generated and unpredictable — never the client's filename, never the
    # user id (a fresh name per upload means a changed avatar naturally invalidates
    # any cached/versioned URL rather than needing a separate cache-busting scheme).
    return f"{uuid.uuid4()}.webp"


async def _can_view_avatar(db: AsyncSession, viewer_id: uuid.UUID, target_id: uuid.UUID) -> bool:
    """Mirrors GET /groups/{group_id}/members's own gate (Capability.members_view)
    rather than inventing a separate permission — an avatar is profile data, so it
    follows the same visibility as the rest of that profile: the viewer must share at
    least one active Home membership with the target and hold members_view there.
    The UUID in the URL is unguessable, but that is not treated as the access control
    — this check is."""
    if viewer_id == target_id:
        return True
    viewer_memberships = (
        await db.scalars(
            select(Membership).where(
                Membership.user_id == viewer_id, Membership.removed_at.is_(None)
            )
        )
    ).all()
    for membership in viewer_memberships:
        shares_group = await db.scalar(
            select(Membership.id).where(
                Membership.group_id == membership.group_id,
                Membership.user_id == target_id,
                Membership.removed_at.is_(None),
            )
        )
        if shares_group is None:
            continue
        capabilities = await capabilities_for(db, membership)
        if Capability.members_view in capabilities:
            return True
    return False


@router.get("/me", response_model=UserResponse)
async def me(auth: AuthContext = Depends(auth_context)) -> UserResponse:
    return user_response(auth.user, auth.session)


@router.put("/me/birthday", response_model=UserResponse)
async def update_my_birthday(
    body: UserBirthdayUpdate,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    auth.user.birth_month = body.birth_month
    auth.user.birth_day = body.birth_day
    auth.user.birth_year = body.birth_year
    db.add(auth.user)
    await db.commit()
    return user_response(auth.user, auth.session)


@router.put("/me/country", response_model=UserResponse)
async def update_my_country(
    body: UserCountryUpdate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    """Set or change the signed-in person's own Country or region preference
    (docs/architecture/location-services.md §21.15, §21.17). Once chosen it is
    changed, not cleared (null is refused).

    Personal: it applies to this account in every Home and is independent of
    Home membership. Adult accounts only; a managed Child session is refused
    server-side (D-26). Never inferred, never audited, never shown to other
    people. Location search's default country is its only consumer."""
    require_adult_session(auth)
    await enforce_rate_limit(
        request, settings, f"user-country:{auth.user.id}", 30, 60, per_client=False
    )
    auth.user.country_code = body.country_code
    db.add(auth.user)
    await db.commit()
    return user_response(auth.user, auth.session)


@router.post("/me/country-reminder/dismiss", response_model=UserResponse)
async def dismiss_country_reminder(
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    """Dismiss the one-time profile completion reminder (D-28 as amended).
    Idempotent; never blocks anything. Adult sessions only."""
    require_adult_session(auth)
    await enforce_rate_limit(
        request, settings, f"user-country-reminder:{auth.user.id}", 30, 60, per_client=False
    )
    if auth.user.country_reminder_dismissed_at is None:
        auth.user.country_reminder_dismissed_at = datetime.now(UTC)
        db.add(auth.user)
        await db.commit()
    return user_response(auth.user, auth.session)


async def _require_app_themes(db: AsyncSession) -> None:
    # A per-person capability gated by its global switch only (ADR 0015) —
    # deliberately not require_feature(...), which would consult a Home
    # override. Unavailable looks exactly like a route that does not exist.
    if not await platform_feature_enabled(db, FeatureKey.app_themes):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


async def _appearance_response(db: AsyncSession, value: Appearance) -> AppearanceResponse:
    welcome = None
    if value.welcome is not None:
        definition = THEMES[value.welcome.theme]
        assert definition.welcome_template is not None
        # Rendered only (override-aware, plain-text substitution); never
        # delivered through notify(). See docs/architecture/app-themes.md.
        title, message = await render_notification(
            db, definition.welcome_template, {"theme_name": definition.name}
        )
        welcome = AppearanceWelcome(
            theme=value.welcome.theme,
            season_starts_on=value.welcome.season_starts_on,
            mode=value.welcome.mode,
            revision=value.welcome.revision,
            title=title,
            message=message,
        )
    return AppearanceResponse(
        seasonal_themes_enabled=value.seasonal_themes_enabled,
        seasonal_themes_entitled=value.seasonal_themes_entitled,
        selected_theme=value.selected_theme,
        effective_theme=value.effective_theme,
        themes=[
            AppearanceThemeOption(
                key=option.key,
                name=option.name,
                seasonal=option.seasonal,
                available=option.available,
                available_until=option.available_until,
                locked=option.locked,
                availability_reason=option.availability_reason,
                available_from=option.available_from,
            )
            for option in value.themes
        ],
        evaluated_at=value.evaluated_at,
        valid_until=value.valid_until,
        timezone=value.timezone,
        activation=value.activation,
        welcome=welcome,
        seasonal_themes_source=value.seasonal_themes_source,
    )


@router.get("/me/appearance", response_model=AppearanceResponse)
async def my_appearance(
    response: Response,
    home_id: uuid.UUID | None = Query(default=None),
    welcome_revisions: bool = Query(default=False),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AppearanceResponse:
    """The signed-in person's own app theme, evaluated in the active Home
    (`home_id`), whose seasonal-themes entitlement decides eligibility.
    Adults and managed children alike: a theme is cosmetic and grants nothing.
    Without `home_id`, or for a Home the person is not entitled in, every
    seasonal theme is locked and the effective theme is Classic.

    `welcome_revisions=true` declares that the client acknowledges a welcome
    by its season and revision, so it may be offered a reissued welcome.
    Without it (older clients) only the original welcome is offered."""
    await _require_app_themes(db)
    # Personal, time-bounded state: never stored by a shared cache.
    response.headers["Cache-Control"] = "no-store"
    zone = effective_timezone(auth.user.timezone, settings.default_timezone)
    value = await appearance_for_user(
        db, auth.user.id, zone, home_id, welcome_revisions=welcome_revisions
    )
    # Persists a selection cleared because the entitlement was lost.
    await db.commit()
    return await _appearance_response(db, value)


@router.put("/me/appearance", response_model=AppearanceResponse)
async def update_my_appearance(
    body: AppearanceUpdate,
    request: Request,
    response: Response,
    welcome_revisions: bool = Query(default=False),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AppearanceResponse:
    await _require_app_themes(db)
    await enforce_rate_limit(request, settings, "appearance-update", 30, 60)
    response.headers["Cache-Control"] = "no-store"
    zone = effective_timezone(auth.user.timezone, settings.default_timezone)
    try:
        value = await update_user_preferences(
            db,
            auth.user.id,
            zone,
            seasonal_themes_enabled=body.seasonal_themes_enabled,
            selected_theme=body.selected_theme,
            selected_theme_given="selected_theme" in body.model_fields_set,
            home_id=body.home_id,
            welcome_acknowledged=body.welcome_acknowledged,
            welcome_season_starts_on=body.welcome_season_starts_on,
            welcome_revision=body.welcome_revision,
            welcome_revisions=welcome_revisions,
        )
    except ThemeSelectionError as exc:
        await db.rollback()
        if exc.code == "not_entitled":
            # The one standard commercial-restriction shape.
            raise commercial_restriction_error(
                CommercialRestrictionCode.plan_feature_unavailable,
                str(exc),
                entitlement=SEASONAL_THEMES_ENTITLEMENT,
            ) from exc
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await db.commit()
    log.info(
        "appearance_preferences_updated",
        seasonal_themes_enabled=value.seasonal_themes_enabled,
        seasonal_themes_source=value.seasonal_themes_source.value,
        effective_theme=value.effective_theme.value,
        welcome_acknowledged=body.welcome_acknowledged is not None,
        welcome_revision=body.welcome_revision,
    )
    return await _appearance_response(db, value)


@router.post("/me/avatar", response_model=UserResponse)
async def upload_my_avatar(
    request: Request,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    await enforce_rate_limit(request, settings, "avatar-upload", 20, 3600)

    raw = await file.read(settings.avatar_max_upload_bytes + 1)
    log.info(
        "avatar_upload_received",
        request_id=getattr(request.state, "request_id", None),
        filename=file.filename or "(none)",
        declared_content_type=file.content_type or "(empty)",
        bytes=len(raw),
    )
    if len(raw) > settings.avatar_max_upload_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "That photo is too large. Please choose one under "
            f"{settings.avatar_max_upload_bytes // (1024 * 1024)} MB.",
        )
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No file was uploaded.")

    # Decoding (never trusting the client's Content-Type or filename) is the real
    # validation here — process_avatar_upload also strips metadata, normalises
    # orientation, crops to a square and re-encodes as WebP.
    try:
        processed = process_avatar_upload(raw)
    except AvatarResourceError as cause:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "That photo is too large to process. Please choose another image.",
        ) from cause
    except UnsupportedImageError as cause:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(cause)) from cause

    storage = get_avatar_storage(settings)
    new_key = _avatar_filename()
    await storage.save(new_key, processed)

    # Only swap the reference — and only clean up the previous file — once the new
    # one is safely written and the DB update has committed. A failure at any point
    # before this leaves the user's existing avatar exactly as it was.
    previous_key = auth.user.avatar_key
    auth.user.avatar_key = new_key
    auth.user.avatar_updated_at = datetime.now(UTC)
    db.add(auth.user)
    await db.commit()

    if previous_key:
        try:
            await storage.delete(previous_key)
        except OSError:  # cleanup best-effort, never fail the request
            await log.awarning("avatar_cleanup_failed", user_id=str(auth.user.id))

    return user_response(auth.user, auth.session)


@router.delete("/me/avatar", response_model=UserResponse)
async def remove_my_avatar(
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    previous_key = auth.user.avatar_key
    if previous_key is None:
        return user_response(auth.user, auth.session)

    auth.user.avatar_key = None
    auth.user.avatar_updated_at = None
    db.add(auth.user)
    await db.commit()

    storage = get_avatar_storage(settings)
    try:
        await storage.delete(previous_key)
    except OSError:  # cleanup best-effort, never fail the request
        await log.awarning("avatar_cleanup_failed", user_id=str(auth.user.id))

    return user_response(auth.user, auth.session)


@router.get("/{user_id}/avatar")
async def get_avatar(
    user_id: uuid.UUID,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    target = await db.get(User, user_id)
    # Deliberately the same response for "doesn't exist", "has no avatar", and "you
    # aren't authorised to see this person" — distinguishing them would let an
    # authenticated user enumerate valid user ids or household membership by probing
    # this endpoint (see dependencies.py::membership_for for the same pattern).
    if target is None or target.avatar_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No avatar set.")
    if not await _can_view_avatar(db, auth.user.id, target.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No avatar set.")

    storage = get_avatar_storage(settings)
    data = await storage.load(target.avatar_key)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No avatar set.")

    return Response(
        content=data,
        media_type=OUTPUT_CONTENT_TYPE,
        headers={"Cache-Control": AVATAR_CACHE_CONTROL},
    )
