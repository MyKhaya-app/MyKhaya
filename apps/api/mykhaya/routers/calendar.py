from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import ColumnElement, and_, delete, func, literal, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.audit import audit
from mykhaya.calendar_occurrences import (
    MAX_RANGE_DAYS,
    EffectiveOccurrence,
    all_day_occurrence_covers_date,
    canonical_occurrences_up_to,
    expand_occurrences,
    is_canonical_occurrence,
    load_exceptions,
    next_occurrence_on_or_after,
    recurrence_candidate_filter,
    upcoming_candidate_filter,
)
from mykhaya.calendar_provisioning import ensure_personal_calendar
from mykhaya.colour_palette import DEFAULT_LABEL_COLOUR_HEX, PALETTE_HEX, ColourToken
from mykhaya.config import Settings, get_settings
from mykhaya.db import get_db
from mykhaya.dependencies import AuthContext, auth_context
from mykhaya.entitlements import (
    CommercialRestrictionCode,
    classify_ordered_resources,
    commercial_restriction_error,
    get_limit,
    require_entitlement,
    require_within_limit,
    retained_member_id,
)
from mykhaya.features import is_feature_enabled, require_feature
from mykhaya.household_permissions import Capability, capabilities_for, require_capability
from mykhaya.location import service as location_service
from mykhaya.location.snapshot import (
    LocationChangeError,
    LocationSnapshot,
    effective_location,
    exception_mode,
    resolve_event_location,
    resolve_occurrence_location,
    snapshot_public,
)
from mykhaya.models import (
    CalendarEvent,
    CalendarEventActivity,
    CalendarEventException,
    CalendarEventLabel,
    CalendarEventMember,
    FeatureKey,
    Group,
    HomeCalendar,
    HouseholdRelationship,
    Invitation,
    LocationMode,
    Membership,
    ProductUsageEventName,
    ProductUsageModule,
    RecurrencePattern,
    User,
)
from mykhaya.notifications.calendar_shares import notify_calendar_share_recipients
from mykhaya.notifications.deep_links import target
from mykhaya.notifications.engine import get_or_create_preferences, notify
from mykhaya.notifications.templates import render_notification
from mykhaya.notifications.visibility import home_viewer_ids_for_event
from mykhaya.schemas import (
    CalendarListResponse,
    EventActivityResponse,
    EventAttendanceUpdate,
    EventCopyDestination,
    EventCopyRequest,
    EventCopyResponse,
    EventCreate,
    EventDetailResponse,
    EventHistoryResponse,
    EventLabelCreate,
    EventLabelResponse,
    EventLabelUpdate,
    EventLabelUsageResponse,
    EventListResponse,
    EventMutationScope,
    EventOccurrence,
    EventReuseSuggestion,
    EventReuseSuggestionListResponse,
    EventUpdate,
    HomeCalendarCreate,
    HomeCalendarDeleteRequest,
    HomeCalendarResponse,
    HomeCalendarUpdate,
    HomeSummaryResponse,
)
from mykhaya.usage import platform_from_request, record_usage_event

# Commercial-plan cleanup: renamed from "calendar.max_calendars" — a
# HomeCalendar is presented to customers as an "event category", not a
# separate calendar (both Free and Family always include the Calendar
# itself; the limit is on how many categories/groupings of events a Home
# can have). See docs/architecture/commercial-entitlements.md#event-categories.
# Governs CalendarEventLabel ("event category") count only — see
# _label_access. Unaffected by Phase 2C.
CALENDAR_LIMIT_KEY = "calendar.max_tags"

# Phase 2C: reintroduces the *name* "calendar.max_calendars" the comment
# above describes as deliberately abandoned, but with a materially
# different, combined-resource-type meaning — see its docstring in
# mykhaya.entitlements.PLAN_DEFINITIONS. Governs how many HomeCalendar rows
# (shared *and* Personal, combined) are usable — see _calendar_access.
CALENDARS_LIMIT_KEY = "calendar.max_calendars"


async def require_calendar_feature(
    home_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> None:
    await require_feature(db, FeatureKey.calendar, home_id)


router = APIRouter(
    prefix="/homes",
    tags=["calendar"],
    dependencies=[Depends(require_calendar_feature)],
)
SYSTEM_LABELS = [
    ("Family", ColourToken.teal),
    ("School", ColourToken.purple),
    ("Work", ColourToken.emerald),
    ("Appointment", ColourToken.orange),
    ("Birthday", ColourToken.rose),
    ("Activity", ColourToken.blue),
    ("Other", ColourToken.slate),
]


def _validate_timezone(value: str) -> None:
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid timezone") from exc


def _validated_recurrence_end_date(
    recurrence: RecurrencePattern,
    recurrence_end_date: date | None,
    start_at: datetime,
    timezone: str,
    is_all_day: bool,
) -> date | None:
    if recurrence == RecurrencePattern.none or recurrence_end_date is None:
        return None
    start_date = start_at.date() if is_all_day else start_at.astimezone(ZoneInfo(timezone)).date()
    if recurrence_end_date < start_date:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Recurrence end date must be on or after the event start date",
        )
    return recurrence_end_date


def _all_day_midnight(value: datetime) -> datetime:
    # An all-day event names calendar dates, not a wall-clock instant in any
    # particular timezone — anchoring it to literal UTC midnight (rather than
    # midnight in the event's/Home's timezone) means its stored instant never
    # depends on a timezone conversion that could push it into the previous
    # or next UTC day. Every reader (this API, the frontend's UTC-based day
    # bucketing) can therefore treat it as a pure date without reference to
    # any timezone.
    as_utc = value.astimezone(UTC)
    return datetime(as_utc.year, as_utc.month, as_utc.day, tzinfo=UTC)


def _normalize_all_day_bounds(start_at: datetime, end_at: datetime) -> tuple[datetime, datetime]:
    # Defense-in-depth: normalize server-side regardless of what a client
    # sent, so an all-day event can never be persisted with a non-midnight
    # boundary that would break the exclusive-end-date contract every
    # calendar view relies on. `end_at` is exclusive (the day after the last
    # calendar date the event covers), matching the existing convention.
    start = _all_day_midnight(start_at)
    end = _all_day_midnight(end_at)
    if end <= start:
        end = start + timedelta(days=1)
    return start, end


async def _ensure_home_calendar(db: AsyncSession, group_id: uuid.UUID) -> HomeCalendar:
    calendar = await db.scalar(
        select(HomeCalendar).where(
            HomeCalendar.group_id == group_id,
            HomeCalendar.is_primary.is_(True),
        )
    )
    if calendar is not None:
        return calendar

    calendar = HomeCalendar(group_id=group_id, name="Home Calendar")
    db.add(calendar)
    await db.flush()

    for index, (name, color) in enumerate(SYSTEM_LABELS):
        db.add(
            CalendarEventLabel(
                group_id=group_id,
                name=name,
                color=PALETTE_HEX[color],
                is_system=True,
                sort_order=(index + 1) * 10,
                # See routers.groups' matching seeding block — only the
                # first default label starts active, matching a new Home
                # always being Free at this point.
                is_active=index == 0,
            )
        )
    await db.flush()
    return calendar


async def _ordered_calendars(db: AsyncSession, group_id: uuid.UUID) -> list[HomeCalendar]:
    """Deterministic priority order for *shared* calendars only: the primary
    calendar always sorts first, then the rest oldest-first. Never randomly
    ordered. Since Phase 2C this list no longer determines the retained Free
    calendar on its own — see _calendar_access, which puts the retained
    member's Personal Calendar ahead of this entire list. On Free the
    primary calendar is therefore *not* the retained calendar; it is the
    first-restricted shared calendar, same as the rest of this list.

    Note: prior to Phase 2C the primary calendar could never be deleted (see
    delete_calendar) specifically because it was always the retained Free
    calendar under the old calendar.max_categories (shared-only) design —
    that invariant no longer holds, and delete_calendar's rule has been
    updated accordingly.

    Personal Calendars (owner_user_id IS NOT NULL) are deliberately excluded
    — they are not a Home-administered, entitlement-gated resource, so they
    never participate in calendar.max_categories counting/classification or
    the /calendar/calendars management list. See list_calendars'
    `personal_calendar` field for how a user's own Personal Calendar is
    surfaced instead."""
    return list(
        (
            await db.scalars(
                select(HomeCalendar)
                .where(
                    HomeCalendar.group_id == group_id,
                    HomeCalendar.owner_user_id.is_(None),
                )
                .order_by(HomeCalendar.is_primary.desc(), HomeCalendar.created_at.asc())
            )
        ).all()
    )


def _personal_calendar_visibility_filter(
    home_id: uuid.UUID, user_id: uuid.UUID
) -> ColumnElement[bool]:
    """A hard privacy boundary, applied to *every* event query regardless of
    the viewer's capabilities (including calendar_view_all — a Home
    admin/partner's blanket visibility must not reach into someone else's
    Personal Calendar). Excludes any event whose calendar is another
    member's Personal Calendar. Events on shared calendars are never
    affected (their calendar's owner_user_id is always NULL). See
    docs/security/threat-model.md on cross-member data leakage."""
    return CalendarEvent.calendar_id.not_in(
        select(HomeCalendar.id).where(
            HomeCalendar.group_id == home_id,
            HomeCalendar.owner_user_id.isnot(None),
            HomeCalendar.owner_user_id != user_id,
        )
    )


def visible_event_filters(
    home_id: uuid.UUID, user_id: uuid.UUID, capabilities: set[Capability] | frozenset[Capability]
) -> list[ColumnElement[bool]]:
    """The established event-visibility rules for one person in one Home:
    this Home only, not deleted, never another member's Personal Calendar,
    and (without calendar_view_all) only events they created or attend.
    Shared by previous-event reuse and previously used locations
    (docs/architecture/location-services.md §21.5)."""
    filters: list[ColumnElement[bool]] = [
        CalendarEvent.group_id == home_id,
        CalendarEvent.deleted_at.is_(None),
        _personal_calendar_visibility_filter(home_id, user_id),
    ]
    if Capability.calendar_view_all not in capabilities:
        filters.append(
            or_(
                CalendarEvent.created_by == user_id,
                CalendarEvent.id.in_(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == user_id
                    )
                ),
            )
        )
    return filters


def visible_exception_calendar_filter(
    home_id: uuid.UUID, user_id: uuid.UUID
) -> ColumnElement[bool]:
    """An occurrence moved onto another member's Personal Calendar stays
    private too (finding F-11): applied to exception rows alongside
    visible_event_filters on their series."""
    return or_(
        CalendarEventException.calendar_id.is_(None),
        CalendarEventException.calendar_id.not_in(
            select(HomeCalendar.id).where(
                HomeCalendar.group_id == home_id,
                HomeCalendar.owner_user_id.isnot(None),
                HomeCalendar.owner_user_id != user_id,
            )
        ),
    )


async def location_source_visible(
    db: AsyncSession, home_id: uuid.UUID, auth: AuthContext, source: dict[str, Any]
) -> bool:
    """Whether the stored event (and occurrence) a reused place came from is
    still visible to this person now. Rechecked whenever such a selection is
    resolved (§21.17); anything malformed or missing is not visible."""
    try:
        event_id = uuid.UUID(str(source.get("event_id")))
        raw_exception = source.get("exception_id")
        exception_id = uuid.UUID(str(raw_exception)) if raw_exception else None
    except (TypeError, ValueError):
        return False
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    visible = await db.scalar(
        select(CalendarEvent.id).where(
            CalendarEvent.id == event_id,
            *visible_event_filters(home_id, auth.user.id, capabilities),
        )
    )
    if visible is None:
        return False
    if exception_id is None:
        return True
    return (
        await db.scalar(
            select(CalendarEventException.id).where(
                CalendarEventException.id == exception_id,
                CalendarEventException.event_id == event_id,
                CalendarEventException.is_deleted.is_(False),
                visible_exception_calendar_filter(home_id, auth.user.id),
            )
        )
        is not None
    )


async def _retained_personal_calendar_id(db: AsyncSession, group_id: uuid.UUID) -> uuid.UUID | None:
    """The retained Free member's own Personal Calendar id (see
    mykhaya.entitlements.retained_member_id) — provisioned on demand if it
    doesn't exist yet (the retained member may simply never have opened
    Calendar themselves), via the same idempotent
    calendar_provisioning.ensure_personal_calendar every other membership-
    creation path already uses. This is what makes the retained member's
    calendar deterministic and always present, rather than "whichever
    member happened to visit Calendar first got the usable one"."""
    retained = await retained_member_id(db, group_id)
    if retained is None:
        return None
    row = await ensure_personal_calendar(db, group_id, retained)
    return row.id


async def _calendar_access(db: AsyncSession, group_id: uuid.UUID) -> dict[uuid.UUID, bool]:
    """True = normal (within the Home's current calendar.max_calendars
    entitlement), False = read_only_due_to_plan — for every *shared*
    HomeCalendar (owner_user_id IS NULL) in this Home. Computed fresh from
    current usage + entitlement on every call — never a persisted flag, so
    it can never drift when the Home's plan changes (upgrade/downgrade/
    re-upgrade all just change what this function returns next time, with
    no migration or backfill needed).

    Phase 2C: the retained Free member's own Personal Calendar (if one
    exists) is prepended to the counting list *ahead of* the shared
    calendars in their existing primary-first-then-oldest order — never
    "oldest calendar overall", which could pick a shared/Family calendar
    instead of a Personal one — so it correctly occupies the Home's one
    calendar.max_calendars=1 slot on Free, pushing every shared calendar
    (including the primary "Home Calendar") to read_only_due_to_plan. See
    mykhaya.entitlements.PLAN_DEFINITIONS' calendar.max_calendars comment.

    The returned map is deliberately filtered down to shared-calendar ids
    only — it is NEVER a safe source of truth for a Personal Calendar's own
    access (a non-retained member's Personal Calendar simply isn't in the
    counting list, which would make a naive `.get(id, False)` read it as
    restricted even on Family, where there is no limit at all). Use
    _personal_calendar_access for a Personal Calendar instead."""
    shared = await _ordered_calendars(db, group_id)
    personal_id = await _retained_personal_calendar_id(db, group_id)
    ordered_ids = ([personal_id] if personal_id is not None else []) + [
        calendar.id for calendar in shared
    ]
    limit = await get_limit(db, group_id, CALENDARS_LIMIT_KEY)
    full_map = classify_ordered_resources(ordered_ids, limit)
    return {calendar.id: full_map[calendar.id] for calendar in shared}


async def _personal_calendar_access(
    db: AsyncSession, group_id: uuid.UUID, owner_user_id: uuid.UUID
) -> bool:
    """True = normal, False = read_only_due_to_plan, for one member's own
    Personal Calendar. Unlike _calendar_access this never depends on list
    membership/ordering: on Family (limit=None) every Personal Calendar is
    always normal, unchanged from before Phase 2C; on Free (limit=1) only
    the retained member's own Personal Calendar is normal — see
    mykhaya.entitlements.retained_member_id. A non-retained member's
    Personal Calendar (only possible after a Family-to-Free downgrade that
    preserved multiple members) is read_only_due_to_plan: preserved and
    still viewable by its owner, but not writable, matching every other
    over-limit resource — see "Downgrade with multiple members" in
    docs/architecture/commercial-entitlements.md."""
    limit = await get_limit(db, group_id, CALENDARS_LIMIT_KEY)
    if limit is None:
        return True
    retained = await retained_member_id(db, group_id)
    return owner_user_id == retained


def _require_calendar_writable(access: dict[uuid.UUID, bool], calendar_id: uuid.UUID) -> None:
    if not access.get(calendar_id, False):
        raise commercial_restriction_error(
            CommercialRestrictionCode.resource_restricted_by_plan,
            "This calendar is included with MyKhaya Family. Upgrade to add or edit events here.",
            entitlement=CALENDARS_LIMIT_KEY,
        )


async def _require_personal_calendar_writable(
    db: AsyncSession, group_id: uuid.UUID, owner_user_id: uuid.UUID
) -> None:
    if not await _personal_calendar_access(db, group_id, owner_user_id):
        raise commercial_restriction_error(
            CommercialRestrictionCode.resource_restricted_by_plan,
            "This calendar is included with MyKhaya Family. Upgrade to add or edit events here.",
            entitlement=CALENDARS_LIMIT_KEY,
        )


async def _ordered_active_labels(db: AsyncSession, group_id: uuid.UUID) -> list[CalendarEventLabel]:
    """Deterministic priority order for commercial classification of the
    *active* event-category labels (see 'Event categories are
    CalendarEventLabel, not HomeCalendar' in
    docs/architecture/commercial-entitlements.md) — lowest sort_order (the
    first seeded default, or the first one a Home ever created) sorts
    first, so it's always the one that stays usable on Free. Only active
    rows are classified; an inactive label is already unreachable for new
    events (see create_event's is_active filter) so it has no commercial
    state to compute."""
    return list(
        (
            await db.scalars(
                select(CalendarEventLabel)
                .where(
                    CalendarEventLabel.group_id == group_id,
                    CalendarEventLabel.is_active.is_(True),
                )
                .order_by(CalendarEventLabel.sort_order.asc(), CalendarEventLabel.created_at.asc())
            )
        ).all()
    )


async def _label_access(db: AsyncSession, group_id: uuid.UUID) -> dict[uuid.UUID, bool]:
    """Same shape/purpose as _calendar_access, for the active event-category
    labels shown on Settings -> Home settings 'Calendars & categories' —
    this is the actual user-facing resource calendar.max_categories governs
    (HomeCalendar's own, separate limit is enforced independently by
    _calendar_access; a Free Home is structurally capped at one
    HomeCalendar anyway, so this is what a Free user actually experiences
    as "1 event category" on the page they use to manage them)."""
    labels = await _ordered_active_labels(db, group_id)
    limit = await get_limit(db, group_id, CALENDAR_LIMIT_KEY)
    return classify_ordered_resources([label.id for label in labels], limit)


def _require_label_selectable(access: dict[uuid.UUID, bool], label_id: uuid.UUID | None) -> None:
    if label_id is not None and not access.get(label_id, False):
        raise commercial_restriction_error(
            CommercialRestrictionCode.resource_restricted_by_plan,
            "This category is included with MyKhaya Family. Upgrade to assign new events to it.",
            entitlement=CALENDAR_LIMIT_KEY,
        )


@router.get("/{home_id}/calendars", response_model=CalendarListResponse)
async def list_calendars(
    home_id: uuid.UUID,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> CalendarListResponse:
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    await _ensure_home_calendar(db, home_id)
    calendars = await _ordered_calendars(db, home_id)
    access = await _calendar_access(db, home_id)
    limit = await get_limit(db, home_id, CALENDARS_LIMIT_KEY)

    personal_calendar = None
    # Managed children are deliberately not provisioned one here — see
    # calendar_provisioning's module docstring.
    if membership.relationship != HouseholdRelationship.child:
        personal_row = await ensure_personal_calendar(db, home_id, auth.user.id)
        await db.commit()
        personal_calendar = HomeCalendarResponse(
            id=personal_row.id,
            name=personal_row.name,
            timezone=personal_row.timezone,
            is_primary=False,
            color=personal_row.color,
            owner_user_id=personal_row.owner_user_id,
            # Phase 2C: normal only for the retained Free member's own
            # Personal Calendar (or unconditionally on Family) — see
            # _personal_calendar_access. A non-retained member viewing
            # their own, now-restricted Personal Calendar still sees it
            # (never hidden), just not writable — matches "preserve data,
            # deny collaboration" for every other over-limit resource.
            commercial_access=(
                "normal"
                if await _personal_calendar_access(db, home_id, auth.user.id)
                else "read_only_due_to_plan"
            ),
            created_at=personal_row.created_at,
        )

    return CalendarListResponse(
        items=[
            HomeCalendarResponse(
                id=calendar.id,
                name=calendar.name,
                timezone=calendar.timezone,
                is_primary=calendar.is_primary,
                color=calendar.color,
                commercial_access=(
                    "normal" if access.get(calendar.id, False) else "read_only_due_to_plan"
                ),
                created_at=calendar.created_at,
            )
            for calendar in calendars
        ],
        limit=limit,
        personal_calendar=personal_calendar,
    )


@router.post("/{home_id}/calendars", response_model=HomeCalendarResponse, status_code=201)
async def create_calendar(
    home_id: uuid.UUID,
    body: HomeCalendarCreate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> HomeCalendarResponse:
    # calendar_edit_all, not calendar_create: a calendar is shared household
    # structure, not any one person's content — same reasoning as
    # create_label above.
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    if body.timezone is not None:
        _validate_timezone(body.timezone)
    await _ensure_home_calendar(db, home_id)

    # Race-safe: serialises concurrent "create another calendar" attempts
    # for this Home so two simultaneous requests can't both observe the
    # same under-limit count and both insert past it — identical pattern to
    # routers.billing.checkout_session's per-Home advisory lock. See
    # mykhaya.entitlements.require_within_limit's docstring.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"calendar:{home_id}"}
    )
    # Creating a new *shared* calendar is governed by calendar.max_calendars
    # (CALENDARS_LIMIT_KEY), counting shared calendars only — Personal Calendars
    # are excluded from this count. (calendar.max_categories is now just a
    # read-only compatibility key; Calendar Tags use calendar.max_tags.) On Free
    # the seeded primary "Home Calendar" alone already fills the limit=1
    # allowance, so this path is unreachable there. Which *existing* calendar
    # (shared or Personal) is currently writable is a separate question — see
    # _calendar_access.
    current_count = await db.scalar(
        select(func.count())
        .select_from(HomeCalendar)
        .where(HomeCalendar.group_id == home_id, HomeCalendar.owner_user_id.is_(None))
    )
    await require_within_limit(db, home_id, CALENDARS_LIMIT_KEY, current_count or 0)

    calendar = HomeCalendar(
        group_id=home_id,
        name=body.name,
        timezone=body.timezone or "Europe/London",
        is_primary=False,
    )
    db.add(calendar)
    await db.flush()
    audit(db, request, "calendar.calendar.created", auth.user.id, home_id, "calendar", calendar.id)
    await db.commit()
    return HomeCalendarResponse(
        id=calendar.id,
        name=calendar.name,
        timezone=calendar.timezone,
        is_primary=False,
        color=calendar.color,
        commercial_access="normal",
        created_at=calendar.created_at,
    )


@router.patch("/{home_id}/calendars/{calendar_id}", response_model=HomeCalendarResponse)
async def update_calendar(
    home_id: uuid.UUID,
    calendar_id: uuid.UUID,
    body: HomeCalendarUpdate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> HomeCalendarResponse:
    # Same capability as create/delete — a shared calendar (including the
    # primary "Home calendar") is Home-administered structure, not any one
    # person's content. HomeCalendarUpdate only ever accepts `color`
    # (StrictModel forbids any other field, including `name`) — see its
    # docstring: the Home calendar's name is a fixed product concept, never
    # user-editable data, enforced structurally rather than by convention.
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    calendar = await db.get(HomeCalendar, calendar_id)
    # Never reachable for a Personal Calendar, regardless of
    # calendar_edit_all — same reasoning as delete_calendar.
    if calendar is None or calendar.group_id != home_id or calendar.owner_user_id is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar could not be found")
    # Since Phase 2C the primary/"Home calendar" is the retained Free
    # calendar's opposite — on Free it is always read_only_due_to_plan (the
    # retained member's Personal Calendar takes the one usable slot instead;
    # see _calendar_access), so this blocks editing it there too. Any shared
    # calendar preserved read-only after a downgrade follows the same
    # "can't edit paid-resource content" rule its events already do.
    access = await _calendar_access(db, home_id)
    _require_calendar_writable(access, calendar.id)

    calendar.color = body.color
    await db.flush()
    audit(db, request, "calendar.calendar.updated", auth.user.id, home_id, "calendar", calendar.id)
    await db.commit()

    return HomeCalendarResponse(
        id=calendar.id,
        name=calendar.name,
        timezone=calendar.timezone,
        is_primary=calendar.is_primary,
        color=calendar.color,
        commercial_access="normal" if access.get(calendar.id, False) else "read_only_due_to_plan",
        created_at=calendar.created_at,
    )


@router.delete("/{home_id}/calendars/{calendar_id}", status_code=204)
async def delete_calendar(
    home_id: uuid.UUID,
    calendar_id: uuid.UUID,
    body: HomeCalendarDeleteRequest,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> None:
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    calendar = await db.get(HomeCalendar, calendar_id)
    # A Personal Calendar is never reachable through this Home-administered
    # endpoint, regardless of calendar_edit_all — it isn't part of the
    # Home's shared calendar set. 404, not 409/403: this endpoint should
    # behave as if another member's (or even the caller's own) Personal
    # Calendar simply isn't a "calendar" in this API's sense.
    if calendar is None or calendar.group_id != home_id or calendar.owner_user_id is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar could not be found")
    # The primary calendar is a structural anchor — every Home needs at
    # least one shared calendar container to resume full Family collaboration
    # on upgrade — so it stays undeletable while it's the Home's *normal*
    # (in-entitlement) shared calendar, which is always true on Family (see
    # _calendar_access: limit=None) and can also be true for a Free Home that
    # has no retained Personal Calendar of its own yet. Since Phase 2C the
    # primary calendar is read_only_due_to_plan on an ordinary Free Home
    # (the retained member's Personal Calendar takes the one usable slot
    # instead), and in that state it's just another excess shared calendar —
    # deletable the same way, for the same reason: a customer's own way to
    # tidy up. _ensure_home_calendar lazily recreates a fresh primary
    # calendar the next time one is needed, so the "always one primary"
    # invariant is preserved across the delete, not violated by it.
    access = await _calendar_access(db, home_id)
    if calendar.is_primary and access.get(calendar.id, False):
        raise HTTPException(status.HTTP_409_CONFLICT, "The primary calendar can't be deleted.")
    # Deliberate, customer-initiated action only — never automatic. Deletes
    # this calendar's own events too (CalendarEvent.calendar_id cascades),
    # which is exactly how a Home voluntarily reduces usage back within a
    # Free limit; see "Reducing usage back within Free" in the architecture
    # doc. Read-only-due-to-plan calendars can still be deleted this way —
    # restriction only ever blocks *creating/editing* paid-resource content,
    # never a customer choosing to remove it.
    await db.execute(delete(HomeCalendar).where(HomeCalendar.id == calendar.id))
    audit(db, request, "calendar.calendar.deleted", auth.user.id, home_id, "calendar", calendar.id)
    await db.commit()


async def _label_map(db: AsyncSession, group_id: uuid.UUID) -> dict[uuid.UUID, CalendarEventLabel]:
    labels = (
        await db.scalars(
            select(CalendarEventLabel)
            .where(CalendarEventLabel.group_id == group_id, CalendarEventLabel.is_active.is_(True))
            .order_by(CalendarEventLabel.sort_order, CalendarEventLabel.name)
            .limit(100)
        )
    ).all()
    return {label.id: label for label in labels}


async def _event_members_map(
    db: AsyncSession, event_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    if not event_ids:
        return {}
    rows = (
        await db.scalars(
            select(CalendarEventMember).where(CalendarEventMember.event_id.in_(event_ids))
        )
    ).all()
    data: dict[uuid.UUID, list[uuid.UUID]] = {}
    for row in rows:
        data.setdefault(row.event_id, []).append(row.user_id)
    return data


def _to_label_response(label: CalendarEventLabel | None) -> EventLabelResponse | None:
    if label is None:
        return None
    return EventLabelResponse(
        id=label.id,
        name=label.name,
        color=label.color,
        is_active=label.is_active,
        sort_order=label.sort_order,
    )


async def _calendar_color_map(db: AsyncSession, group_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """Every calendar in the Home (shared and Personal alike) mapped to its
    own colour — the fallback an event on it renders with when it carries no
    label. One query per request, reused across every event in the response,
    same shape as _label_map/_event_members_map."""
    rows = (await db.scalars(select(HomeCalendar).where(HomeCalendar.group_id == group_id))).all()
    return {row.id: row.color for row in rows}


async def _selected_location(
    db: AsyncSession,
    settings: Settings,
    home_id: uuid.UUID,
    auth: AuthContext,
    intent: str | None,
    reference: str | None,
) -> LocationSnapshot | None:
    """The place behind a search selection, resolved server-side (never from
    client coordinates) and only for the same person and Home within the
    selection's lifetime. None unless the intent is 'select'."""
    if intent != "select":
        return None
    if not await is_feature_enabled(db, FeatureKey.location_search, home_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "location_search_unavailable", "message": "Location search isn't available."},
        )
    try:
        resolved = await location_service.resolve_selection_with_source(
            settings, reference, actor_id=str(auth.user.id), home_id=str(home_id)
        )
    except location_service.SelectionUnavailableError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {
                "code": "location_selection_unavailable",
                "message": "We couldn't use that place right now. Save it as text or try again.",
            },
        ) from None
    if resolved is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "code": "location_selection_expired",
                "message": "That place selection has expired. Search again.",
            },
        )
    if resolved.source is not None and not await location_source_visible(
        db, home_id, auth, resolved.source
    ):
        # The event it came from was deleted or is no longer visible.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "code": "location_selection_expired",
                "message": "That place is no longer available. Choose it again or type it.",
            },
        )
    return resolved.snapshot


def _location_change_error(exc: LocationChangeError) -> HTTPException:
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        {"code": "location_change_invalid", "message": str(exc)},
    )


def _own_occurrence(event: CalendarEvent) -> EffectiveOccurrence:
    """The base event's own definition, expressed as a (never-overridden)
    EffectiveOccurrence — for the handful of call sites (create_event,
    event_detail, the returned row of an update_event) that render "this
    event's own start/end" rather than an occurrence found via
    expand_occurrences."""
    return EffectiveOccurrence(
        occurrence_start=event.start_at,
        start_at=event.start_at,
        end_at=event.end_at,
        title=event.title,
        description=event.description,
        is_all_day=event.is_all_day,
        location_text=event.location_text,
        calendar_id=event.calendar_id,
        label_id=event.label_id,
        reminder_minutes=event.reminder_minutes,
        member_ids_override=None,
        is_overridden=False,
        location_snapshot=event.location_snapshot,
    )


def _occurrence(
    event: CalendarEvent,
    effective: EffectiveOccurrence,
    label: CalendarEventLabel | None,
    member_ids: list[uuid.UUID],
    calendar_color: str,
) -> EventOccurrence:
    return EventOccurrence(
        occurrence_id=f"{event.id}:{effective.occurrence_start.isoformat()}",
        event_id=event.id,
        calendar_id=effective.calendar_id,
        title=effective.title,
        start_at=effective.start_at,
        end_at=effective.end_at,
        is_all_day=effective.is_all_day,
        timezone=event.timezone,
        description=effective.description,
        location_text=effective.location_text,
        location_snapshot=snapshot_public(effective.location_snapshot),
        location_mode=effective.location_mode.value if effective.location_mode else None,
        label=_to_label_response(label),
        calendar_color=calendar_color,
        member_ids=(
            [uuid.UUID(str(value)) for value in effective.member_ids_override]
            if effective.member_ids_override is not None
            else member_ids
        ),
        recurrence=event.recurrence,
        recurrence_end_date=event.recurrence_end_date,
        reminder_minutes=effective.reminder_minutes,
        created_by=event.created_by,
        updated_at=event.updated_at,
        occurrence_start=effective.occurrence_start,
        is_overridden=effective.is_overridden,
    )


async def _record_activity(
    db: AsyncSession,
    event: CalendarEvent,
    actor_id: uuid.UUID,
    action: str,
    summary: str,
) -> None:
    db.add(
        CalendarEventActivity(
            group_id=event.group_id,
            event_id=event.id,
            actor_user_id=actor_id,
            action=action,
            summary=summary,
        )
    )


SERIES_EDIT_ACTIONS = frozenset(
    {
        "event.updated",
        "event.series_split",
        "event.future_deleted",
    }
)


async def _event_history(
    db: AsyncSession,
    event: CalendarEvent,
    occurrence_start: datetime | None = None,
) -> EventHistoryResponse:
    """Build the narrow history shown in event details.

    Successful edit activity is authoritative for a series' last-edited
    instant. An occurrence exception has no separate activity stream, so its
    own updated_at/last_edited_by pair is the scoped fallback. Occurrence
    activity is deliberately excluded from the base series history.
    """
    creator_name = await db.scalar(select(User.display_name).where(User.id == event.created_by))

    if occurrence_start is not None and event.recurrence != RecurrencePattern.none:
        exception = await db.scalar(
            select(CalendarEventException).where(
                CalendarEventException.event_id == event.id,
                CalendarEventException.occurrence_start == occurrence_start,
            )
        )
        if exception is not None and not exception.is_deleted:
            editor_name = None
            if exception.last_edited_by is not None:
                editor_name = await db.scalar(
                    select(User.display_name).where(User.id == exception.last_edited_by)
                )
            status: Literal["available", "never_edited", "unavailable"] = (
                "available"
                if creator_name is not None
                and event.created_at is not None
                and editor_name is not None
                and exception.updated_at is not None
                else "unavailable"
            )
            return EventHistoryResponse(
                status=status,
                created_by_display_name=creator_name,
                created_at=event.created_at,
                last_edited_by_display_name=editor_name,
                last_edited_at=exception.updated_at,
            )

    activity = (
        await db.scalars(
            select(CalendarEventActivity)
            .where(
                CalendarEventActivity.event_id == event.id,
                CalendarEventActivity.action.in_(SERIES_EDIT_ACTIONS),
            )
            .order_by(CalendarEventActivity.created_at.desc())
            .limit(1)
        )
    ).first()
    if activity is None:
        status = (
            "never_edited"
            if creator_name is not None and event.created_at is not None
            else "unavailable"
        )
        return EventHistoryResponse(
            status=status,
            created_by_display_name=creator_name,
            created_at=event.created_at,
            last_edited_by_display_name=None,
            last_edited_at=None,
        )

    editor_name = None
    if activity.actor_user_id is not None:
        editor_name = await db.scalar(
            select(User.display_name).where(User.id == activity.actor_user_id)
        )
    status = (
        "available"
        if creator_name is not None
        and event.created_at is not None
        and editor_name is not None
        and activity.created_at is not None
        else "unavailable"
    )
    return EventHistoryResponse(
        status=status,
        created_by_display_name=creator_name,
        created_at=event.created_at,
        last_edited_by_display_name=editor_name,
        last_edited_at=activity.created_at,
    )


def _format_event_when(event: CalendarEvent, start_at: datetime | None = None) -> str:
    """`start_at` lets a caller acting on a single occurrence (rather than
    the base event's own recurrence anchor) render the *actual* occurrence
    date in a notification — required for occurrence/future-scope wording
    (Phase 9): "communicate the changed occurrence", not the series'
    original first date. Defaults to `event.start_at`, i.e. unchanged
    behaviour for whole-series notifications."""
    tz: tzinfo
    try:
        tz = ZoneInfo(event.timezone)
    except ZoneInfoNotFoundError:
        tz = UTC
    local_start = (start_at if start_at is not None else event.start_at).astimezone(tz)
    if event.is_all_day:
        return local_start.strftime("%A, %d %B")
    return local_start.strftime("%A, %d %B at %H:%M")


async def _notify_members_added(
    db: AsyncSession,
    settings: Settings,
    event: CalendarEvent,
    actor_id: uuid.UUID,
    actor_name: str,
    recipient_ids: set[uuid.UUID],
    version_marker: int,
) -> None:
    """One "added to an event" notification per newly-assigned member, never
    the actor themselves. `version_marker` (CalendarEvent.version, already
    incremented for this mutation before this is called) makes the
    idempotency key distinct per actual mutation — a retried/duplicate
    request that re-applies the *same* version never reaches here twice
    anyway, since update_event's optimistic-concurrency check
    (expected_updated_at) rejects it before any of this runs; this is
    belt-and-braces against NotificationDelivery's own unique constraint,
    consistent with mykhaya.notifications.reminders' key construction."""
    when = _format_event_when(event)
    title, body = await render_notification(
        db,
        "calendar.event.member_added",
        {"actor_name": actor_name, "event_title": event.title, "event_when": when},
    )
    for recipient_id in recipient_ids:
        if recipient_id == actor_id:
            continue
        await notify(
            db,
            settings=settings,
            recipient_user_id=recipient_id,
            notification_type="event_invitation",
            title=title,
            body=body,
            idempotency_key=f"calendar_event_member_added:{event.id}:{recipient_id}:{version_marker}",
            group_id=event.group_id,
            related_entity_type="calendar_event",
            related_entity_id=event.id,
            deep_link=target("calendar_event", event.id),
        )


async def _notify_visible_members_event_created(
    db: AsyncSession,
    settings: Settings,
    event: CalendarEvent,
    actor_id: uuid.UUID,
    actor_name: str,
    recipient_ids: set[uuid.UUID],
) -> None:
    """Notify visible Home members who were not explicitly assigned.

    Explicit assignees keep the established "added to an event" copy. This
    path covers members with calendar_view_all, who can see the event without
    a CalendarEventMember row, and avoids implying that they were assigned.
    """
    if not recipient_ids:
        return
    when = _format_event_when(event)
    title, body = await render_notification(
        db,
        "calendar.event.shared_created",
        {"actor_name": actor_name, "event_title": event.title, "event_when": when},
    )
    for recipient_id in recipient_ids:
        if recipient_id == actor_id:
            continue
        await notify(
            db,
            settings=settings,
            recipient_user_id=recipient_id,
            notification_type="event_invitation",
            title=title,
            body=body,
            idempotency_key=f"calendar_event_visible_created:{event.id}:{recipient_id}",
            group_id=event.group_id,
            related_entity_type="calendar_event",
            related_entity_id=event.id,
            deep_link=target("calendar_event", event.id),
        )


async def _notify_members_removed(
    db: AsyncSession,
    settings: Settings,
    event: CalendarEvent,
    actor_id: uuid.UUID,
    actor_name: str,
    recipient_ids: set[uuid.UUID],
    version_marker: int,
) -> None:
    title, body = await render_notification(
        db,
        "calendar.event.member_removed",
        {"actor_name": actor_name, "event_title": event.title},
    )
    for recipient_id in recipient_ids:
        if recipient_id == actor_id:
            continue
        await notify(
            db,
            settings=settings,
            recipient_user_id=recipient_id,
            notification_type="event_updated",
            title=title,
            body=body,
            idempotency_key=f"calendar_event_member_removed:{event.id}:{recipient_id}:{version_marker}",
            group_id=event.group_id,
            related_entity_type="calendar_event",
            related_entity_id=event.id,
            deep_link=target("calendar_event", event.id),
        )


async def _notify_members_event_updated(
    db: AsyncSession,
    settings: Settings,
    event: CalendarEvent,
    actor_id: uuid.UUID,
    actor_name: str,
    recipient_ids: set[uuid.UUID],
    version_marker: int,
    *,
    occurrence_start: datetime | None = None,
    scope_note: str | None = None,
) -> None:
    """`occurrence_start`/`scope_note` are set only for an occurrence- or
    future-scoped edit (Phase 9): the "when" must reflect the actual
    occurrence changed, and the body must say so explicitly rather than
    reading as if the whole series moved. `version_marker` alone (no
    occurrence_start baked into the idempotency key) already produces a
    distinct key per edit for this event — a second edit bumps
    event.version, so a genuine double-submit of the *same* edit still
    dedupes correctly."""
    when = _format_event_when(event, occurrence_start)
    title, body = await render_notification(
        db,
        "calendar.event.updated",
        {"actor_name": actor_name, "event_title": event.title, "event_when": when},
    )
    if scope_note:
        body = f"{body} ({scope_note})"
    for recipient_id in recipient_ids:
        if recipient_id == actor_id:
            continue
        await notify(
            db,
            settings=settings,
            recipient_user_id=recipient_id,
            notification_type="event_updated",
            title=title,
            body=body,
            idempotency_key=f"calendar_event_updated:{event.id}:{recipient_id}:{version_marker}",
            group_id=event.group_id,
            related_entity_type="calendar_event",
            related_entity_id=event.id,
            deep_link=target("calendar_event", event.id),
        )


async def _notify_members_event_cancelled(
    db: AsyncSession,
    settings: Settings,
    event: CalendarEvent,
    actor_id: uuid.UUID,
    actor_name: str,
    recipient_ids: set[uuid.UUID],
    *,
    scope_note: str | None = None,
    idempotency_suffix: str = "",
) -> None:
    """`idempotency_suffix` distinguishes an occurrence-scoped cancellation
    from the whole-series one for the SAME event — required so deleting
    one occurrence and later deleting the entire series don't collide on
    the same idempotency key (which would silently drop the second
    notification) — see Phase 9's per-scope delivery requirement."""
    title, body = await render_notification(
        db, "calendar.event.cancelled", {"actor_name": actor_name, "event_title": event.title}
    )
    if scope_note:
        body = f"{body} ({scope_note})"
    for recipient_id in recipient_ids:
        if recipient_id == actor_id:
            continue
        await notify(
            db,
            settings=settings,
            recipient_user_id=recipient_id,
            notification_type="event_cancelled",
            title=title,
            body=body,
            idempotency_key=f"calendar_event_cancelled:{event.id}:{recipient_id}{idempotency_suffix}",
            group_id=event.group_id,
            related_entity_type="calendar_event",
            related_entity_id=event.id,
            deep_link=target("calendar_event", event.id),
        )


@router.get("/{home_id}/event-labels", response_model=list[EventLabelResponse])
async def labels(
    home_id: uuid.UUID,
    include_inactive: bool = False,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[EventLabelResponse]:
    """Active-only by default — this is what the event-creation dropdown
    (calendar/page.tsx) uses, and an inactive/locked category must never be
    selectable there. Settings -> Home settings' management page passes
    include_inactive=True so it can show every label (including ones a Free
    Home can't currently use) with an accurate commercial_access, per "Event
    categories are CalendarEventLabel, not HomeCalendar" in
    docs/architecture/commercial-entitlements.md."""
    await require_capability(home_id, Capability.calendar_view, auth, db)
    await _ensure_home_calendar(db, home_id)
    query = select(CalendarEventLabel).where(CalendarEventLabel.group_id == home_id)
    if not include_inactive:
        query = query.where(CalendarEventLabel.is_active.is_(True))
    rows = (
        await db.scalars(
            query.order_by(CalendarEventLabel.sort_order, CalendarEventLabel.name).limit(100)
        )
    ).all()

    access = await _label_access(db, home_id)
    limit = await get_limit(db, home_id, CALENDAR_LIMIT_KEY)
    active_count = await db.scalar(
        select(func.count())
        .select_from(CalendarEventLabel)
        .where(CalendarEventLabel.group_id == home_id, CalendarEventLabel.is_active.is_(True))
    )
    can_activate_another = limit is None or (active_count or 0) < limit

    def _access_for(row: CalendarEventLabel) -> str:
        normal = access.get(row.id, False) if row.is_active else can_activate_another
        return "normal" if normal else "read_only_due_to_plan"

    return [
        EventLabelResponse(
            id=row.id,
            name=row.name,
            color=row.color,
            is_active=row.is_active,
            sort_order=row.sort_order,
            commercial_access=_access_for(row),
        )
        for row in rows
    ]


async def _label_name_taken(
    db: AsyncSession, home_id: uuid.UUID, name: str, exclude_id: uuid.UUID | None = None
) -> bool:
    query = select(CalendarEventLabel.id).where(
        CalendarEventLabel.group_id == home_id, CalendarEventLabel.name == name
    )
    if exclude_id is not None:
        query = query.where(CalendarEventLabel.id != exclude_id)
    return await db.scalar(query) is not None


@router.post("/{home_id}/event-labels", response_model=EventLabelResponse, status_code=201)
async def create_label(
    home_id: uuid.UUID,
    body: EventLabelCreate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> EventLabelResponse:
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    if await _label_name_taken(db, home_id, body.name):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A calendar or category with that name already exists."
        )
    # Race-safe, identical pattern to create_calendar above — a new label is
    # always created active, so this is the actual user-facing "add another
    # event category" action calendar.max_categories governs (see "Event
    # categories are CalendarEventLabel, not HomeCalendar" in
    # docs/architecture/commercial-entitlements.md).
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"labels:{home_id}"}
    )
    current_count = await db.scalar(
        select(func.count())
        .select_from(CalendarEventLabel)
        .where(CalendarEventLabel.group_id == home_id, CalendarEventLabel.is_active.is_(True))
    )
    await require_within_limit(db, home_id, CALENDAR_LIMIT_KEY, current_count or 0)

    row = CalendarEventLabel(
        group_id=home_id,
        name=body.name,
        color=body.color,
        is_system=False,
    )
    db.add(row)
    await db.flush()
    audit(db, request, "calendar.label.created", auth.user.id, home_id, "label", row.id)
    await db.commit()
    return EventLabelResponse(
        id=row.id,
        name=row.name,
        color=row.color,
        is_active=row.is_active,
        sort_order=row.sort_order,
    )


@router.patch("/{home_id}/event-labels/{label_id}", response_model=EventLabelResponse)
async def update_label(
    home_id: uuid.UUID,
    label_id: uuid.UUID,
    body: EventLabelUpdate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> EventLabelResponse:
    # calendar_edit_all, not calendar_edit_own: a calendar/category is shared
    # household structure, not any one person's content — the same capability
    # already gates creating one.
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    label = await db.get(CalendarEventLabel, label_id)
    if label is None or label.group_id != home_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That calendar or category could not be found."
        )
    if body.name is not None and body.name != label.name:
        if await _label_name_taken(db, home_id, body.name, exclude_id=label.id):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "A calendar or category with that name already exists."
            )
        label.name = body.name
    if body.color is not None:
        label.color = body.color
    if body.is_active is not None:
        # Transition-safe: only reactivating an *inactive* label is a new
        # commitment against calendar.max_categories — deactivating, or
        # resubmitting an already-active label's current state, never
        # blocks. Race-safe under the same lock create_label uses, so the
        # two endpoints can't both push the active count past the limit.
        if body.is_active and not label.is_active:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"labels:{home_id}"}
            )
            current_count = await db.scalar(
                select(func.count())
                .select_from(CalendarEventLabel)
                .where(
                    CalendarEventLabel.group_id == home_id,
                    CalendarEventLabel.is_active.is_(True),
                    CalendarEventLabel.id != label.id,
                )
            )
            await require_within_limit(db, home_id, CALENDAR_LIMIT_KEY, current_count or 0)
        label.is_active = body.is_active
    await db.flush()
    audit(db, request, "calendar.label.updated", auth.user.id, home_id, "label", label.id)
    await db.commit()
    return EventLabelResponse(
        id=label.id,
        name=label.name,
        color=label.color,
        is_active=label.is_active,
        sort_order=label.sort_order,
    )


@router.get("/{home_id}/event-labels/{label_id}/usage", response_model=EventLabelUsageResponse)
async def label_usage(
    home_id: uuid.UUID,
    label_id: uuid.UUID,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> EventLabelUsageResponse:
    """How many events currently carry this Calendar Tag — shown on the
    delete-confirmation sheet so an authorised user can see the blast radius
    before deleting it (see delete_label below). Counts base CalendarEvent
    rows, not expanded recurring occurrences: a weekly series is one event
    with one Calendar Tag, regardless of how many occurrences it produces."""
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    label = await db.get(CalendarEventLabel, label_id)
    if label is None or label.group_id != home_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That calendar or category could not be found."
        )
    count = await db.scalar(
        select(func.count())
        .select_from(CalendarEvent)
        .where(CalendarEvent.label_id == label_id, CalendarEvent.deleted_at.is_(None))
    )
    return EventLabelUsageResponse(event_count=count or 0)


@router.delete("/{home_id}/event-labels/{label_id}", status_code=204)
async def delete_label(
    home_id: uuid.UUID,
    label_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Deletes a Calendar Tag. Never deletes an event, never touches any
    HomeCalendar, and never moves an event to a different calendar —
    calendar_events.label_id has an `ON DELETE SET NULL` foreign key (see
    CalendarEvent.label_id in models.py, created by migration 0003), so the
    single DELETE below atomically clears label_id on every event that
    carried this tag, in the same transaction, entirely at the database
    level — there is no separate cleanup step (and so nothing that could run
    non-atomically, or accidentally reassign those events to another tag,
    or copy this tag's colour onto them). Those events keep their calendar,
    participants, dates, recurrence and notifications untouched, and simply
    fall back to their calendar's own colour like any other untagged event
    already does (event.label?.color ?? event.calendar_color — unchanged by
    this endpoint). No CalendarEventLabel is currently "protected": `
    is_system` marks the Home's seeded defaults for information only and is
    never read to block anything, so every label — system-seeded or
    custom, including one currently over the Home's plan limit
    (read_only_due_to_plan) — may be deleted, mirroring how an
    over-the-limit HomeCalendar can still be voluntarily deleted."""
    await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    label = await db.get(CalendarEventLabel, label_id)
    if label is None or label.group_id != home_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That calendar or category could not be found."
        )
    await db.execute(delete(CalendarEventLabel).where(CalendarEventLabel.id == label.id))
    audit(db, request, "calendar.label.deleted", auth.user.id, home_id, "label", label.id)
    await db.commit()


@router.get("/{home_id}/events", response_model=EventListResponse)
async def list_events(
    home_id: uuid.UUID,
    start_at: datetime,
    end_at: datetime,
    page: int = Query(default=1, ge=1, le=10_000),
    page_size: int = Query(default=200, ge=1, le=400),
    q: str | None = Query(default=None, max_length=80),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> EventListResponse:
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    calendar_preferences = await get_or_create_preferences(db, auth.user.id)
    if end_at <= start_at:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid date range")
    if end_at - start_at > timedelta(days=MAX_RANGE_DAYS):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Date range is too large")

    filters = [
        CalendarEvent.group_id == home_id,
        CalendarEvent.deleted_at.is_(None),
        recurrence_candidate_filter(start_at, end_at),
        # Unconditional: applies even to calendar_view_all holders — see
        # _personal_calendar_visibility_filter.
        _personal_calendar_visibility_filter(home_id, auth.user.id),
    ]
    if Capability.calendar_view_all not in capabilities:
        filters.append(
            or_(
                CalendarEvent.created_by == auth.user.id,
                CalendarEvent.id.in_(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == auth.user.id
                    )
                ),
            )
        )
    if q:
        term = f"%{q.strip()}%"
        filters.append(
            or_(
                CalendarEvent.title.ilike(term),
                CalendarEvent.description.ilike(term),
                CalendarEvent.location_text.ilike(term),
            )
        )

    rows = (
        await db.scalars(
            select(CalendarEvent)
            .where(and_(*filters))
            .order_by(CalendarEvent.start_at.asc())
            .offset((page - 1) * page_size)
            .limit(page_size + 1)
        )
    ).all()
    has_more = len(rows) > page_size
    events = rows[:page_size]
    if not calendar_preferences.show_declined_events:
        declined_ids = set(
            (
                await db.scalars(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.event_id.in_([event.id for event in events]),
                        CalendarEventMember.user_id == auth.user.id,
                        CalendarEventMember.attendance_status == "declined",
                    )
                )
            ).all()
        )
        events = [event for event in events if event.id not in declined_ids]
    label_by_id = await _label_map(db, home_id)
    members_by_event = await _event_members_map(db, [event.id for event in events])
    calendar_colors = await _calendar_color_map(db, home_id)
    exceptions_by_event = await load_exceptions(db, [event.id for event in events])

    items: list[EventOccurrence] = []
    for event in events:
        member_ids = members_by_event.get(event.id, [])
        exceptions = exceptions_by_event.get(event.id, {})
        for effective in expand_occurrences(event, start_at, end_at, exceptions):
            label = label_by_id.get(effective.label_id) if effective.label_id else None
            color = calendar_colors.get(effective.calendar_id, DEFAULT_LABEL_COLOUR_HEX)
            items.append(_occurrence(event, effective, label, member_ids, color))

    items.sort(key=lambda item: item.start_at)
    return EventListResponse(items=items, next_page=page + 1 if has_more else None)


@router.get("/{home_id}/event-suggestions", response_model=EventReuseSuggestionListResponse)
async def event_suggestions(
    home_id: uuid.UUID,
    q: str = Query(min_length=2, max_length=80),
    limit: int = Query(default=5, ge=1, le=5),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EventReuseSuggestionListResponse:
    """Return a small, permission-filtered history for the Add Event title field."""
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    preferences = await get_or_create_preferences(db, auth.user.id)
    term = q.strip()
    if len(term) < 2:
        return EventReuseSuggestionListResponse(items=[])

    filters = [
        *visible_event_filters(home_id, auth.user.id, capabilities),
        CalendarEvent.title.ilike(f"%{term}%"),
    ]
    rows = list(
        (
            await db.scalars(
                select(CalendarEvent)
                .where(and_(*filters))
                .order_by(CalendarEvent.created_at.desc())
                .limit(100)
            )
        ).all()
    )
    if not preferences.show_declined_events and rows:
        declined_ids = set(
            (
                await db.scalars(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.event_id.in_([event.id for event in rows]),
                        CalendarEventMember.user_id == auth.user.id,
                        CalendarEventMember.attendance_status == "declined",
                    )
                )
            ).all()
        )
        rows = [event for event in rows if event.id not in declined_ids]

    normalized_term = term.casefold()
    ranked = sorted(
        rows,
        key=lambda event: (
            0
            if event.title.casefold() == normalized_term
            else 1
            if event.title.casefold().startswith(normalized_term)
            else 2,
            -event.created_at.timestamp(),
        ),
    )
    seen: set[tuple[object, ...]] = set()
    items: list[EventReuseSuggestion] = []
    reuse_places = await is_feature_enabled(db, FeatureKey.location_search, home_id)
    for event in ranked:
        duration_seconds = int((event.end_at - event.start_at).total_seconds())
        fingerprint = (
            event.title.casefold(),
            event.calendar_id,
            event.label_id,
            event.description,
            event.location_text,
            event.reminder_minutes,
            event.is_all_day,
            event.timezone,
            duration_seconds,
        )
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        # The caller may view this event (filters above), so its saved place
        # may be reused: as a server-held selection reference, never as
        # coordinates the client could alter.
        place = snapshot_public(event.location_snapshot) if reuse_places else None
        reference = (
            await location_service.reuse_selection(
                settings,
                str(auth.user.id),
                str(home_id),
                event.location_snapshot,
                source={"event_id": str(event.id), "exception_id": None},
            )
            if place is not None
            else None
        )
        items.append(
            EventReuseSuggestion(
                source_event_id=event.id,
                title=event.title,
                start_at=event.start_at,
                end_at=event.end_at,
                is_all_day=event.is_all_day,
                timezone=event.timezone,
                description=event.description,
                location_text=event.location_text,
                calendar_id=event.calendar_id,
                label_id=event.label_id,
                reminder_minutes=event.reminder_minutes,
                location_snapshot=place if reference else None,
                location_selection=reference,
            )
        )
        if len(items) >= limit:
            break
    return EventReuseSuggestionListResponse(items=items)


# Registered ahead of GET /{home_id}/events/{event_id} deliberately — Starlette
# matches path templates in registration order, and "upcoming" would otherwise
# be swallowed by that route's {event_id}: uuid.UUID converter (422, not a
# fall-through) before ever reaching this one.
@router.get("/{home_id}/events/upcoming", response_model=EventListResponse)
async def list_upcoming_events(
    home_id: uuid.UUID,
    after: datetime,
    limit: int = Query(default=3, ge=1, le=20),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> EventListResponse:
    """The next `limit` occurrences across the Home's own calendars whose
    start is on/after `after` — powers Home -> "Coming up". Deliberately not
    date-range bounded like list_events: candidate CalendarEvent rows are
    selected by upcoming_candidate_filter ("could this series ever produce
    an occurrence on/after `after`", bounded by how many event definitions
    the Home has, never by how far in the future that occurrence falls),
    and next_occurrence_on_or_after computes the exact next occurrence per
    candidate in memory — so there is no arbitrary future-date horizon, and
    no risk of an unbounded scan or N+1 query. Same visibility rules as
    list_events (Personal Calendar boundary + calendar_view_all gating),
    just reused rather than duplicated."""
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    calendar_preferences = await get_or_create_preferences(db, auth.user.id)

    filters = [
        CalendarEvent.group_id == home_id,
        CalendarEvent.deleted_at.is_(None),
        upcoming_candidate_filter(after),
        # Unconditional: applies even to calendar_view_all holders — see
        # _personal_calendar_visibility_filter.
        _personal_calendar_visibility_filter(home_id, auth.user.id),
    ]
    if Capability.calendar_view_all not in capabilities:
        filters.append(
            or_(
                CalendarEvent.created_by == auth.user.id,
                CalendarEvent.id.in_(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == auth.user.id
                    )
                ),
            )
        )

    events = (await db.scalars(select(CalendarEvent).where(and_(*filters)))).all()
    if not calendar_preferences.show_declined_events:
        declined_ids = set(
            (
                await db.scalars(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.event_id.in_([event.id for event in events]),
                        CalendarEventMember.user_id == auth.user.id,
                        CalendarEventMember.attendance_status == "declined",
                    )
                )
            ).all()
        )
        events = [event for event in events if event.id not in declined_ids]
    label_by_id = await _label_map(db, home_id)
    members_by_event = await _event_members_map(db, [event.id for event in events])
    calendar_colors = await _calendar_color_map(db, home_id)
    exceptions_by_event = await load_exceptions(db, [event.id for event in events])

    candidates: list[EventOccurrence] = []
    for event in events:
        exceptions = exceptions_by_event.get(event.id, {})
        effective = next_occurrence_on_or_after(event, after, exceptions)
        if effective is None:
            continue
        label = label_by_id.get(effective.label_id) if effective.label_id else None
        member_ids = members_by_event.get(event.id, [])
        color = calendar_colors.get(effective.calendar_id, DEFAULT_LABEL_COLOUR_HEX)
        candidates.append(_occurrence(event, effective, label, member_ids, color))

    candidates.sort(key=lambda item: item.start_at)
    return EventListResponse(items=candidates[:limit], next_page=None)


@router.post("/{home_id}/events", response_model=EventOccurrence, status_code=201)
async def create_event(
    home_id: uuid.UUID,
    body: EventCreate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EventOccurrence:
    await require_capability(home_id, Capability.calendar_create, auth, db)
    _validate_timezone(body.timezone)
    if body.end_at <= body.start_at:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "End must be after start")
    start_at, end_at = body.start_at, body.end_at
    if body.is_all_day:
        start_at, end_at = _normalize_all_day_bounds(start_at, end_at)
    recurrence_end_date = _validated_recurrence_end_date(
        body.recurrence,
        body.recurrence_end_date,
        start_at,
        body.timezone,
        body.is_all_day,
    )
    calendar_preferences = await get_or_create_preferences(db, auth.user.id)

    home_calendar = await _ensure_home_calendar(db, home_id)
    calendar_row = home_calendar
    if body.calendar_id is not None and body.calendar_id != calendar_row.id:
        target_calendar = await db.get(HomeCalendar, body.calendar_id)
        if target_calendar is None or target_calendar.group_id != home_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar could not be found")
        calendar_row = target_calendar
    elif body.calendar_id is None:
        # Phase 2C: on a Free Home the shared "Home Calendar" is always
        # read_only_due_to_plan (see _calendar_access — the retained
        # member's own Personal Calendar takes the one usable slot
        # instead), so defaulting an unqualified create-event there would
        # silently 403 every ordinary personal-organiser use of Calendar
        # on Free. Default instead to the caller's own Personal Calendar —
        # exactly the "automatically provisioned personal calendar is
        # usable" experience Free is meant to have. Family is unaffected:
        # the shared calendar is always normal there (limit=None), so this
        # branch never triggers and existing default-to-shared behaviour
        # is unchanged.
        access = await _calendar_access(db, home_id)
        if not access.get(home_calendar.id, False):
            calendar_row = await ensure_personal_calendar(db, home_id, auth.user.id)

    # Personal calendar default is a preference, not a permission grant. Only
    # honour it when it belongs to this Home and remains writable for the
    # current user; otherwise retain the established primary/personal fallback.
    if body.calendar_id is None:
        if calendar_preferences.default_calendar_id is not None:
            preferred = await db.get(HomeCalendar, calendar_preferences.default_calendar_id)
            if preferred is not None and preferred.group_id == home_id:
                if preferred.owner_user_id in (None, auth.user.id):
                    try:
                        if preferred.owner_user_id is not None:
                            await _require_personal_calendar_writable(db, home_id, auth.user.id)
                        else:
                            _require_calendar_writable(
                                await _calendar_access(db, home_id), preferred.id
                            )
                        calendar_row = preferred
                    except HTTPException:
                        pass

    if calendar_row.owner_user_id is not None:
        # Personal Calendar: only its owner may create events on it. 404,
        # not 403 — this endpoint must behave as if another member's
        # Personal Calendar doesn't exist, not merely that it's off-limits.
        if calendar_row.owner_user_id != auth.user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar could not be found")
        # Phase 2C: a Personal Calendar is entitlement-gated too, via the
        # retained-member check — see _personal_calendar_access. Always
        # normal on Family; on Free this only ever blocks a non-retained
        # member's own Personal Calendar preserved from a downgrade.
        await _require_personal_calendar_writable(db, home_id, calendar_row.owner_user_id)
    else:
        access = await _calendar_access(db, home_id)
        _require_calendar_writable(access, calendar_row.id)
    if body.label_id is not None:
        label = await db.scalar(
            select(CalendarEventLabel).where(
                CalendarEventLabel.id == body.label_id,
                CalendarEventLabel.group_id == home_id,
                CalendarEventLabel.is_active.is_(True),
            )
        )
        if label is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That label could not be found")
        # An active label preserved past a downgrade (never auto-deactivated
        # — see _label_access) must not be assignable to a *new* event; only
        # the Home's current calendar.max_categories worth of labels stay
        # selectable. Inactive labels already 404 above, so this only ever
        # catches the "over the limit but still active" case.
        _require_label_selectable(await _label_access(db, home_id), body.label_id)

    requested_members = sorted(set(body.member_ids + [auth.user.id]))
    if calendar_row.owner_user_id is not None and set(requested_members) != {auth.user.id}:
        # A Personal Calendar event can never be assigned to anyone else —
        # otherwise it would be a way to share an event (and bypass
        # events.shared.enabled) without ever touching a shared calendar.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Events on your Personal Calendar can't be assigned to other members.",
        )
    if requested_members:
        rows = (
            await db.scalars(
                select(Membership.user_id).where(
                    Membership.group_id == home_id,
                    Membership.removed_at.is_(None),
                    Membership.user_id.in_(requested_members),
                )
            )
        ).all()
        if set(rows) != set(requested_members):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A selected member is invalid",
            )

    # A "shared event" is one assigned to more than just its creator — see
    # docs/architecture/commercial-entitlements.md#shared-family-events.
    # Checked against events.shared.enabled directly, never derived from
    # home.max_members: a Free Home that's already at its member limit could
    # otherwise never even reach this check, which would make the two
    # entitlements silently redundant rather than each meaning what they say.
    if len(requested_members) > 1:
        await require_entitlement(db, home_id, "events.shared.enabled")

    selected = await _selected_location(
        db, settings, home_id, auth, body.location_intent, body.location_selection
    )
    try:
        location = resolve_event_location(
            intent=body.location_intent,
            requested_text=body.location_text,
            current_text=None,
            current_snapshot=None,
            selected=selected,
        )
    except LocationChangeError as exc:
        raise _location_change_error(exc) from None

    event = CalendarEvent(
        group_id=home_id,
        calendar_id=calendar_row.id,
        label_id=body.label_id,
        title=" ".join(body.title.strip().split()),
        description=body.description,
        start_at=start_at,
        end_at=end_at,
        is_all_day=body.is_all_day,
        timezone=body.timezone,
        location_text=location.text,
        location_snapshot=location.snapshot,
        # A missing event reminder remains NULL. The notification scanner
        # resolves the attendee's current personal default at delivery time;
        # it must not copy one person's preference into shared event state.
        reminder_minutes=body.reminder_minutes,
        recurrence=body.recurrence,
        recurrence_interval=body.recurrence_interval,
        recurrence_until=body.recurrence_until,
        recurrence_end_date=recurrence_end_date,
        recurrence_count=body.recurrence_count,
        created_by=auth.user.id,
        last_edited_by=auth.user.id,
    )
    db.add(event)
    await db.flush()

    for user_id in requested_members:
        db.add(CalendarEventMember(group_id=home_id, event_id=event.id, user_id=user_id))

    await _record_activity(db, event, auth.user.id, "event.created", "created this event")
    audit(db, request, "calendar.event.created", auth.user.id, home_id, "event", event.id)
    await _notify_members_added(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        set(requested_members),
        event.version,
    )
    await _notify_visible_members_event_created(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        await home_viewer_ids_for_event(db, event) - set(requested_members),
    )
    await notify_calendar_share_recipients(
        db,
        settings,
        event,
        actor_user_id=auth.user.id,
        actor_name=auth.user.display_name,
        action="created",
        version_marker=event.version,
    )
    await db.commit()
    await db.refresh(event)
    await record_usage_event(
        db,
        event_name=ProductUsageEventName.calendar_event_created,
        platform=platform_from_request(request),
        module=ProductUsageModule.calendar,
        user_id=auth.user.id,
        group_id=home_id,
        event_key=f"calendar-event-created:{event.id}",
    )
    if selected is not None:
        await location_service.record_selection_saved(settings)

    label = await db.get(CalendarEventLabel, event.label_id) if event.label_id else None
    return _occurrence(event, _own_occurrence(event), label, requested_members, calendar_row.color)


@router.post("/{home_id}/events/{event_id}/copy", response_model=EventCopyResponse, status_code=201)
async def copy_event(
    home_id: uuid.UUID,
    event_id: uuid.UUID,
    body: EventCopyRequest,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EventCopyResponse:
    """Create independent, non-recurring copies of an event occurrence."""
    membership = await require_capability(home_id, Capability.calendar_create, auth, db)
    capabilities = await capabilities_for(db, membership)
    source = await db.scalar(
        select(CalendarEvent).where(
            CalendarEvent.id == event_id,
            CalendarEvent.group_id == home_id,
            CalendarEvent.deleted_at.is_(None),
            _personal_calendar_visibility_filter(home_id, auth.user.id),
            or_(
                CalendarEvent.created_by == auth.user.id,
                CalendarEvent.id.in_(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == auth.user.id
                    )
                ),
                literal(Capability.calendar_view_all in capabilities),
            ),
        )
    )
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That event could not be found")
    if source.recurrence != RecurrencePattern.none:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Copy a specific occurrence of a recurring event",
        )

    calendar_row = await db.get(HomeCalendar, source.calendar_id)
    if calendar_row is None or calendar_row.group_id != home_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar could not be found")
    if calendar_row.owner_user_id is not None:
        if calendar_row.owner_user_id != auth.user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar could not be found")
        await _require_personal_calendar_writable(db, home_id, auth.user.id)
    else:
        _require_calendar_writable(await _calendar_access(db, home_id), calendar_row.id)

    member_ids = sorted(
        set(
            (
                await db.scalars(
                    select(CalendarEventMember.user_id).where(
                        CalendarEventMember.event_id == source.id
                    )
                )
            ).all()
        )
    )
    label = await db.get(CalendarEventLabel, source.label_id) if source.label_id else None
    if len(member_ids) > 1:
        await require_entitlement(db, home_id, "events.shared.enabled")
    tz = ZoneInfo(source.timezone)
    local_start = source.start_at.astimezone(tz)
    local_end = source.end_at.astimezone(tz)
    day_span = (local_end.date() - local_start.date()).days
    copied: list[EventOccurrence] = []
    destinations = body.destinations or [
        EventCopyDestination(
            date=destination,
            start_time=body.start_time,
            end_time=body.end_time,
        )
        for destination in body.destination_dates
    ]
    for destination_row in destinations:
        destination = destination_row.date
        if source.is_all_day:
            start_at = datetime.combine(destination, datetime.min.time(), tzinfo=UTC)
            end_at = datetime.combine(
                destination + timedelta(days=day_span), datetime.min.time(), tzinfo=UTC
            )
        else:
            start_clock = destination_row.start_time or local_start.timetz().replace(tzinfo=None)
            end_clock = destination_row.end_time or local_end.timetz().replace(tzinfo=None)
            start_at = datetime.combine(destination, start_clock, tzinfo=tz)
            end_at = datetime.combine(destination + timedelta(days=day_span), end_clock, tzinfo=tz)
            if end_at <= start_at:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "Copy times must produce a valid event",
                )
        # A retry of the same copy request must not fan out another identical
        # event. This deliberately scopes the guard to the actor and copied
        # event's complete persisted shape; unrelated user-created duplicates
        # remain valid.
        existing = await db.scalar(
            select(CalendarEvent).where(
                CalendarEvent.group_id == home_id,
                CalendarEvent.calendar_id == source.calendar_id,
                CalendarEvent.created_by == auth.user.id,
                CalendarEvent.deleted_at.is_(None),
                CalendarEvent.title == source.title,
                CalendarEvent.start_at == start_at,
                CalendarEvent.end_at == end_at,
                CalendarEvent.description == source.description,
                CalendarEvent.location_text == source.location_text,
            )
        )
        if existing is not None:
            existing_members = sorted(
                set(
                    (
                        await db.scalars(
                            select(CalendarEventMember.user_id).where(
                                CalendarEventMember.event_id == existing.id
                            )
                        )
                    ).all()
                )
            )
            copied.append(
                _occurrence(
                    existing, _own_occurrence(existing), label, existing_members, calendar_row.color
                )
            )
            continue
        event = CalendarEvent(
            group_id=home_id,
            calendar_id=source.calendar_id,
            label_id=source.label_id,
            title=source.title,
            description=source.description,
            start_at=start_at,
            end_at=end_at,
            is_all_day=source.is_all_day,
            timezone=source.timezone,
            location_text=source.location_text,
            # The source's selected place travels with the copy (same Home,
            # source visible, destination writable — checked above). No
            # provider request is made.
            location_snapshot=source.location_snapshot,
            reminder_minutes=source.reminder_minutes,
            recurrence=RecurrencePattern.none,
            recurrence_interval=1,
            created_by=auth.user.id,
            last_edited_by=auth.user.id,
        )
        db.add(event)
        await db.flush()
        for user_id in member_ids:
            db.add(CalendarEventMember(group_id=home_id, event_id=event.id, user_id=user_id))
        await _record_activity(db, event, auth.user.id, "event.copied", "copied this event")
        audit(db, request, "calendar.event.copied", auth.user.id, home_id, "event", event.id)
        await _notify_members_added(
            db,
            settings,
            event,
            auth.user.id,
            auth.user.display_name,
            set(member_ids),
            event.version,
        )
        await _notify_visible_members_event_created(
            db,
            settings,
            event,
            auth.user.id,
            auth.user.display_name,
            await home_viewer_ids_for_event(db, event) - set(member_ids),
        )
        await notify_calendar_share_recipients(
            db,
            settings,
            event,
            actor_user_id=auth.user.id,
            actor_name=auth.user.display_name,
            action="created",
            version_marker=event.version,
        )
        copied.append(
            _occurrence(event, _own_occurrence(event), label, member_ids, calendar_row.color)
        )
    await db.commit()
    return EventCopyResponse(items=copied)


@router.put("/{home_id}/events/{event_id}/attendance")
async def update_event_attendance(
    home_id: uuid.UUID,
    event_id: uuid.UUID,
    body: EventAttendanceUpdate,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_capability(home_id, Capability.calendar_view, auth, db)
    member = await db.scalar(
        select(CalendarEventMember).where(
            CalendarEventMember.event_id == event_id,
            CalendarEventMember.group_id == home_id,
            CalendarEventMember.user_id == auth.user.id,
        )
    )
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "You are not an attendee of this event.")
    member.attendance_status = body.status
    await db.commit()
    return {"status": member.attendance_status}


@router.get("/{home_id}/events/{event_id}", response_model=EventDetailResponse)
async def event_detail(
    home_id: uuid.UUID,
    event_id: uuid.UUID,
    occurrence_start: datetime | None = Query(default=None),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> EventDetailResponse:
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    event = await db.scalar(
        select(CalendarEvent).where(
            CalendarEvent.id == event_id,
            CalendarEvent.group_id == home_id,
            CalendarEvent.deleted_at.is_(None),
            # Unconditional, even for calendar_view_all holders — see
            # _personal_calendar_visibility_filter.
            _personal_calendar_visibility_filter(home_id, auth.user.id),
        )
    )
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That event could not be found")
    if Capability.calendar_view_all not in capabilities:
        assigned = await db.scalar(
            select(CalendarEventMember.id).where(
                CalendarEventMember.event_id == event.id,
                CalendarEventMember.user_id == auth.user.id,
            )
        )
        if event.created_by != auth.user.id and assigned is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That event could not be found")

    label = await db.get(CalendarEventLabel, event.label_id) if event.label_id else None
    event_calendar = await db.get(HomeCalendar, event.calendar_id)
    calendar_color = (
        event_calendar.color if event_calendar is not None else DEFAULT_LABEL_COLOUR_HEX
    )
    member_ids = [
        row.user_id
        for row in (
            await db.scalars(
                select(CalendarEventMember).where(CalendarEventMember.event_id == event.id)
            )
        ).all()
    ]
    activity_rows = (
        await db.scalars(
            select(CalendarEventActivity)
            .where(CalendarEventActivity.event_id == event.id)
            .order_by(CalendarEventActivity.created_at.desc())
            .limit(50)
        )
    ).all()
    return EventDetailResponse(
        event=_occurrence(event, _own_occurrence(event), label, member_ids, calendar_color),
        activity=[
            EventActivityResponse(
                id=row.id,
                action=row.action,
                summary=row.summary,
                actor_user_id=row.actor_user_id,
                created_at=row.created_at,
            )
            for row in activity_rows
        ],
        history=await _event_history(db, event, occurrence_start),
    )


async def _validated_requested_members(
    db: AsyncSession,
    home_id: uuid.UUID,
    body_member_ids: list[uuid.UUID],
    created_by: uuid.UUID,
    is_personal_calendar: bool,
) -> list[uuid.UUID]:
    """Shared participant validation for occurrence/future-scope edits —
    the exact same rule the whole-series path already enforces (creator
    always included, Personal Calendar events can never be assigned to
    anyone else, every requested member must be a live Home member).
    """
    requested_members = sorted(set(body_member_ids + [created_by]))
    if is_personal_calendar and set(requested_members) != {created_by}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Events on your Personal Calendar can't be assigned to other members.",
        )
    if requested_members:
        rows = (
            await db.scalars(
                select(Membership.user_id).where(
                    Membership.group_id == home_id,
                    Membership.removed_at.is_(None),
                    Membership.user_id.in_(requested_members),
                )
            )
        ).all()
        if set(rows) != set(requested_members):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "A selected member is invalid"
            )
    return requested_members


def _truncate_series_after(event: CalendarEvent, last_kept_start: datetime) -> None:
    """Ends `event`'s series so `last_kept_start` is its final occurrence —
    used by both the "future" split (edit) and "future" delete paths to
    truncate the OLD/historical series.

    Deliberately sets `recurrence_end_date` (a plain calendar date, inclusive
    of its own day — see that column's docstring in models.py) rather than
    `recurrence_until`: a plain calendar date is what "this and future" is
    actually cutting off at (the day after `last_kept_start`), and is the
    natural, exact thing to set here regardless of `recurrence_until`'s own
    handling. (`expand_occurrences`/`next_occurrence_on_or_after` used to
    check `recurrence_until` one candidate too late, letting exactly one
    occurrence past the intended boundary through — that has since been
    fixed at the source in calendar_occurrences.py, but this function still
    prefers `recurrence_end_date` on its own merits.) `recurrence_until` is
    left exactly as it was; if the series already had an EARLIER
    recurrence_end_date, that stricter existing bound is preserved rather
    than being loosened.
    """
    tz: tzinfo
    try:
        tz = ZoneInfo(event.timezone)
    except ZoneInfoNotFoundError:
        tz = UTC
    last_kept_date = last_kept_start.astimezone(tz).date()
    if event.recurrence_end_date is None or last_kept_date < event.recurrence_end_date:
        event.recurrence_end_date = last_kept_date


async def _validated_label(
    db: AsyncSession, home_id: uuid.UUID, label_id: uuid.UUID | None
) -> None:
    if label_id is None:
        return
    new_label = await db.scalar(
        select(CalendarEventLabel).where(
            CalendarEventLabel.id == label_id,
            CalendarEventLabel.group_id == home_id,
            CalendarEventLabel.is_active.is_(True),
        )
    )
    if new_label is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That label could not be found")
    _require_label_selectable(await _label_access(db, home_id), label_id)


async def _apply_occurrence_edit(
    db: AsyncSession,
    request: Request,
    event: CalendarEvent,
    is_personal_calendar: bool,
    auth: AuthContext,
    settings: Settings,
    body: EventUpdate,
    start_at: datetime,
    end_at: datetime,
    selected: LocationSnapshot | None,
    *,
    clear_allowed: bool,
) -> EventOccurrence:
    """ "This occurrence only": create/update a CalendarEventException for
    body.occurrence_start (already validated by the caller as a real
    canonical occurrence of `event`) — never touches the base event row.
    Idempotent under retry via ON CONFLICT DO UPDATE keyed on
    (event_id, occurrence_start) — a double-submit updates the same row
    to the same requested values rather than creating a duplicate."""
    await _validated_label(db, event.group_id, body.label_id)
    requested_members = await _validated_requested_members(
        db, event.group_id, body.member_ids, event.created_by, is_personal_calendar
    )
    assert body.occurrence_start is not None

    existing_exception = await db.scalar(
        select(CalendarEventException)
        .where(
            CalendarEventException.event_id == event.id,
            CalendarEventException.occurrence_start == body.occurrence_start,
        )
        .with_for_update()
    )
    live_exception = (
        existing_exception
        if existing_exception is not None and not existing_exception.is_deleted
        else None
    )
    try:
        location = resolve_occurrence_location(
            intent=body.location_intent,
            requested_text=body.location_text,
            series_text=event.location_text,
            series_snapshot=event.location_snapshot,
            existing=live_exception,
            selected=selected,
            clear_allowed=clear_allowed,
        )
    except LocationChangeError as exc:
        raise _location_change_error(exc) from None

    title = " ".join(body.title.strip().split())
    base_members = (
        await db.scalars(
            select(CalendarEventMember.user_id).where(CalendarEventMember.event_id == event.id)
        )
    ).all()
    if existing_exception is not None:
        unchanged = (
            not existing_exception.is_deleted
            and existing_exception.title == title
            and existing_exception.description == body.description
            and existing_exception.start_at == start_at
            and existing_exception.end_at == end_at
            and existing_exception.is_all_day == body.is_all_day
            and exception_mode(existing_exception.location_mode, existing_exception.location_text)
            == location.mode
            and existing_exception.location_text == location.text
            and existing_exception.location_snapshot == location.snapshot
            and existing_exception.label_id == body.label_id
            and existing_exception.reminder_minutes == body.reminder_minutes
            and existing_exception.member_ids == [str(user_id) for user_id in requested_members]
        )
    else:
        # Without an exception the occurrence's effective times are its
        # canonical slot, not the series anchor (event.start_at/end_at only
        # describe the first occurrence) — see calendar_occurrences.
        canonical_end = body.occurrence_start + (event.end_at - event.start_at)
        unchanged = (
            event.title == title
            and event.description == body.description
            and start_at == body.occurrence_start
            and end_at == canonical_end
            and event.is_all_day == body.is_all_day
            and (
                location.mode == LocationMode.inherit
                or (
                    location.mode == LocationMode.replacement
                    and location.text == event.location_text
                    and location.snapshot == event.location_snapshot
                )
            )
            and event.label_id == body.label_id
            and event.reminder_minutes == body.reminder_minutes
            and sorted(base_members) == requested_members
        )
    if unchanged:
        current_location = effective_location(
            event.location_text, event.location_snapshot, existing_exception
        )
        effective = (
            EffectiveOccurrence(
                occurrence_start=body.occurrence_start,
                start_at=existing_exception.start_at or start_at,
                end_at=existing_exception.end_at or end_at,
                title=existing_exception.title or title,
                description=existing_exception.description,
                is_all_day=(
                    existing_exception.is_all_day
                    if existing_exception.is_all_day is not None
                    else body.is_all_day
                ),
                location_text=current_location.text,
                calendar_id=existing_exception.calendar_id or event.calendar_id,
                label_id=existing_exception.label_id,
                reminder_minutes=existing_exception.reminder_minutes,
                member_ids_override=(
                    [uuid.UUID(str(value)) for value in existing_exception.member_ids]
                    if existing_exception.member_ids is not None
                    else None
                ),
                is_overridden=existing_exception is not None,
                location_snapshot=current_location.snapshot,
                location_mode=current_location.mode,
            )
            if existing_exception is not None
            else EffectiveOccurrence(
                occurrence_start=body.occurrence_start,
                start_at=body.occurrence_start,
                end_at=body.occurrence_start + (event.end_at - event.start_at),
                title=event.title,
                description=event.description,
                is_all_day=event.is_all_day,
                location_text=event.location_text,
                calendar_id=event.calendar_id,
                label_id=event.label_id,
                reminder_minutes=event.reminder_minutes,
                member_ids_override=None,
                is_overridden=False,
                location_snapshot=event.location_snapshot,
            )
        )
        label = await db.get(CalendarEventLabel, effective.label_id) if effective.label_id else None
        calendar_colors = await _calendar_color_map(db, event.group_id)
        return _occurrence(
            event,
            effective,
            label,
            [
                uuid.UUID(str(value))
                for value in (
                    effective.member_ids_override
                    if effective.member_ids_override is not None
                    else base_members
                )
            ],
            calendar_colors.get(event.calendar_id, DEFAULT_LABEL_COLOUR_HEX),
        )

    values = {
        "group_id": event.group_id,
        "event_id": event.id,
        "occurrence_start": body.occurrence_start,
        "is_deleted": False,
        "title": title,
        "description": body.description,
        "start_at": start_at,
        "end_at": end_at,
        "is_all_day": body.is_all_day,
        "location_text": location.text,
        "location_mode": location.mode,
        "location_snapshot": location.snapshot,
        "label_id": body.label_id,
        "reminder_minutes": body.reminder_minutes,
        "member_ids": [str(user_id) for user_id in requested_members],
        "created_by": auth.user.id,
        "last_edited_by": auth.user.id,
    }
    immutable_on_conflict = ("group_id", "event_id", "occurrence_start", "created_by")
    update_values = {
        key: value for key, value in values.items() if key not in immutable_on_conflict
    }
    stmt = (
        pg_insert(CalendarEventException)
        .values(**values)
        .on_conflict_do_update(
            constraint="uq_event_exception_occurrence",
            set_=update_values,
        )
        .returning(CalendarEventException)
        # The row may already be in this session (existing_exception above);
        # without populate_existing the identity map would keep its old
        # values and a re-edit would answer with the previous state.
        .execution_options(populate_existing=True)
    )
    exception = (await db.execute(stmt)).scalars().first()
    assert exception is not None

    await _record_activity(
        db, event, auth.user.id, "event.occurrence_updated", "updated one occurrence"
    )
    audit(
        db,
        request,
        "calendar.event.occurrence_updated",
        auth.user.id,
        event.group_id,
        "event",
        event.id,
    )

    visible_ids = await home_viewer_ids_for_event(db, event)
    await _notify_members_event_updated(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        set(requested_members) | visible_ids,
        event.version,
        occurrence_start=start_at,
        scope_note="this occurrence only",
    )

    await db.commit()

    if selected is not None:
        await location_service.record_selection_saved(settings)
    saved_location = effective_location(event.location_text, event.location_snapshot, exception)
    label = await db.get(CalendarEventLabel, body.label_id) if body.label_id else None
    calendar_colors = await _calendar_color_map(db, event.group_id)
    color = calendar_colors.get(event.calendar_id, DEFAULT_LABEL_COLOUR_HEX)
    effective = EffectiveOccurrence(
        occurrence_start=exception.occurrence_start,
        start_at=exception.start_at or start_at,
        end_at=exception.end_at or end_at,
        title=exception.title or title,
        description=exception.description,
        is_all_day=exception.is_all_day if exception.is_all_day is not None else body.is_all_day,
        location_text=saved_location.text,
        calendar_id=event.calendar_id,
        label_id=exception.label_id,
        reminder_minutes=exception.reminder_minutes,
        member_ids_override=requested_members,
        is_overridden=True,
        location_snapshot=saved_location.snapshot,
        location_mode=saved_location.mode,
    )
    return _occurrence(event, effective, label, requested_members, color)


async def _apply_future_split_edit(
    db: AsyncSession,
    request: Request,
    home_id: uuid.UUID,
    event: CalendarEvent,
    is_personal_calendar: bool,
    auth: AuthContext,
    settings: Settings,
    body: EventUpdate,
    start_at: datetime,
    end_at: datetime,
    recurrence_end_date: date | None,
    selected: LocationSnapshot | None,
) -> EventOccurrence:
    """ "This and future occurrences": split the series at
    body.occurrence_start. The OLD event row is truncated to end
    immediately before the split (history preserved, untouched); a NEW
    CalendarEvent row is created starting at the split point carrying the
    requested edit, inherits the old series' current participants, and
    takes over any exceptions at/after the split point (an exception
    strictly before the split stays attached to the historical series —
    Phase 5/6's explicit requirement). One transaction: the old series can
    never end up truncated without the new one existing, and vice versa —
    both changes are flushed together and committed once at the end."""
    assert body.occurrence_start is not None
    canonical = canonical_occurrences_up_to(event, body.occurrence_start)
    # Caller already confirmed len(canonical) > 1 (a split at the very
    # first occurrence is redirected to a plain whole-series edit instead).
    occurrences_before_split = len(canonical) - 1
    last_kept_start = canonical[-2]

    await _validated_label(db, home_id, body.label_id)
    requested_members = await _validated_requested_members(
        db, home_id, body.member_ids, event.created_by, is_personal_calendar
    )

    # Preserve the *intended total occurrence count* across the split
    # rather than copying the old total onto the new series (which would
    # silently extend the series) — see Phase 5's explicit requirement.
    # An explicit new count/until (different from the pre-split value) is
    # trusted as the user's deliberate choice for the future series.
    new_recurrence_count: int | None
    if body.recurrence_count is not None and body.recurrence_count == event.recurrence_count:
        new_recurrence_count = (
            event.recurrence_count - occurrences_before_split
            if event.recurrence_count is not None
            else None
        )
    else:
        new_recurrence_count = body.recurrence_count
    # recurrence_until is an absolute cutoff instant, not a counter, so it
    # carries none of recurrence_count's "total length" ambiguity — the
    # user's submitted value is used as-is for the new series.
    new_recurrence_until = body.recurrence_until
    # The new series' location follows the same rules as a whole-series edit,
    # starting from the series being split (its place is kept unless changed).
    try:
        location = resolve_event_location(
            intent=body.location_intent,
            requested_text=body.location_text,
            current_text=event.location_text,
            current_snapshot=event.location_snapshot,
            selected=selected,
        )
    except LocationChangeError as exc:
        raise _location_change_error(exc) from None

    new_event = CalendarEvent(
        group_id=home_id,
        calendar_id=event.calendar_id,
        label_id=body.label_id,
        title=" ".join(body.title.strip().split()),
        description=body.description,
        start_at=start_at,
        end_at=end_at,
        is_all_day=body.is_all_day,
        timezone=body.timezone,
        location_text=location.text,
        location_snapshot=location.snapshot,
        reminder_minutes=body.reminder_minutes,
        recurrence=body.recurrence,
        recurrence_interval=body.recurrence_interval,
        recurrence_until=new_recurrence_until,
        recurrence_end_date=recurrence_end_date,
        recurrence_count=new_recurrence_count,
        created_by=event.created_by,
        # This row is a continuation of the original series, not a new
        # user-created event. Preserve the original historical origin.
        created_at=event.created_at,
        last_edited_by=auth.user.id,
    )
    db.add(new_event)
    await db.flush()

    for user_id in requested_members:
        db.add(CalendarEventMember(group_id=home_id, event_id=new_event.id, user_id=user_id))

    # Truncate the OLD series immediately after its last kept occurrence —
    # see _truncate_series_after's own docstring for why recurrence_end_date,
    # not recurrence_until.
    _truncate_series_after(event, last_kept_start)
    if event.recurrence_count is not None:
        event.recurrence_count = occurrences_before_split
    event.last_edited_by = auth.user.id
    event.version += 1

    # Migrate exceptions at/after the split point to the new series;
    # anything strictly before stays attached to the historical one.
    exception_rows = (
        await db.scalars(
            select(CalendarEventException).where(CalendarEventException.event_id == event.id)
        )
    ).all()
    for exception in exception_rows:
        if exception.occurrence_start >= body.occurrence_start:
            exception.event_id = new_event.id
            exception.last_edited_by = auth.user.id

    await _record_activity(
        db,
        event,
        auth.user.id,
        "event.series_split",
        "split the series — this and future occurrences updated",
    )
    await _record_activity(
        db,
        new_event,
        auth.user.id,
        "event.series_split",
        "continued the series after the split",
    )
    audit(
        db,
        request,
        "calendar.event.future_updated",
        auth.user.id,
        home_id,
        "event",
        new_event.id,
    )

    visible_ids = await home_viewer_ids_for_event(db, new_event)
    await _notify_members_event_updated(
        db,
        settings,
        new_event,
        auth.user.id,
        auth.user.display_name,
        set(requested_members) | visible_ids,
        new_event.version,
        occurrence_start=start_at,
        scope_note="this and future occurrences",
    )

    await db.commit()
    await db.refresh(new_event)

    label = await db.get(CalendarEventLabel, new_event.label_id) if new_event.label_id else None
    event_calendar = await db.get(HomeCalendar, new_event.calendar_id)
    calendar_color = (
        event_calendar.color if event_calendar is not None else DEFAULT_LABEL_COLOUR_HEX
    )
    return _occurrence(
        new_event, _own_occurrence(new_event), label, requested_members, calendar_color
    )


@router.patch("/{home_id}/events/{event_id}", response_model=EventOccurrence)
async def update_event(
    home_id: uuid.UUID,
    event_id: uuid.UUID,
    body: EventUpdate,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EventOccurrence:
    membership = await require_capability(home_id, Capability.calendar_edit_own, auth, db)
    _validate_timezone(body.timezone)
    if body.end_at <= body.start_at:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "End must be after start")
    start_at, end_at = body.start_at, body.end_at
    if body.is_all_day:
        start_at, end_at = _normalize_all_day_bounds(start_at, end_at)
    recurrence_end_date = _validated_recurrence_end_date(
        body.recurrence,
        body.recurrence_end_date,
        start_at,
        body.timezone,
        body.is_all_day,
    )

    event = await db.scalar(
        select(CalendarEvent)
        .where(
            CalendarEvent.id == event_id,
            CalendarEvent.group_id == home_id,
            CalendarEvent.deleted_at.is_(None),
            # Unconditional, even for calendar_edit_all holders below — see
            # _personal_calendar_visibility_filter. An event can't be edited
            # by someone who isn't even allowed to know it exists.
            _personal_calendar_visibility_filter(home_id, auth.user.id),
        )
        .with_for_update()
    )
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That event could not be found")
    event_calendar = await db.get(HomeCalendar, event.calendar_id)
    is_personal_calendar = event_calendar is not None and event_calendar.owner_user_id is not None
    if event.created_by != membership.user_id and not is_personal_calendar:
        await require_capability(home_id, Capability.calendar_edit_all, auth, db)
    # Optimistic concurrency is checked only for a whole-series edit — an
    # occurrence/future-scoped edit never mutates the base event's own
    # updated_at (occurrence: touches only its exception row; future:
    # touches a NEW row), so comparing against the base event's
    # updated_at would produce spurious conflicts between two people
    # editing two different occurrences of the same series at once. The
    # row-level `with_for_update()` lock above still serialises concurrent
    # requests against this same event; finer-grained per-occurrence
    # conflict detection is a documented follow-up, not a security gap.
    if body.scope == "series" and event.updated_at != body.expected_updated_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "This event changed. Reload and try again.")
    if is_personal_calendar:
        # Phase 2C: entitlement-gated — same reasoning as create_event.
        assert event_calendar is not None and event_calendar.owner_user_id is not None
        await _require_personal_calendar_writable(db, home_id, event_calendar.owner_user_id)
    else:
        access = await _calendar_access(db, home_id)
        _require_calendar_writable(access, event.calendar_id)

    selected = await _selected_location(
        db, settings, home_id, auth, body.location_intent, body.location_selection
    )
    if body.scope != "series":
        if event.recurrence == RecurrencePattern.none:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This event does not repeat")
        assert body.occurrence_start is not None  # enforced by EventUpdate's own validator
        if not is_canonical_occurrence(event, body.occurrence_start):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "That occurrence does not belong to this recurring event",
            )
        if body.scope == "occurrence":
            return await _apply_occurrence_edit(
                db,
                request,
                event,
                is_personal_calendar,
                auth,
                settings,
                body,
                start_at,
                end_at,
                selected,
                clear_allowed=await is_feature_enabled(db, FeatureKey.location_search, home_id),
            )
        # scope == "future". A split at the series' very first occurrence
        # has no history to preserve — fall through to the ordinary
        # whole-series edit below instead of leaving a dead, occurrence-
        # less historical row behind.
        if len(canonical_occurrences_up_to(event, body.occurrence_start)) > 1:
            return await _apply_future_split_edit(
                db,
                request,
                home_id,
                event,
                is_personal_calendar,
                auth,
                settings,
                body,
                start_at,
                end_at,
                recurrence_end_date,
                selected,
            )

    try:
        location = resolve_event_location(
            intent=body.location_intent,
            requested_text=body.location_text,
            current_text=event.location_text,
            current_snapshot=event.location_snapshot,
            selected=selected,
        )
    except LocationChangeError as exc:
        raise _location_change_error(exc) from None

    # Transition-safe, same rule as shared events/routines: only a genuine
    # *change* of label is checked against the entitlement — resaving an
    # event with the label it already had (even one that's now over the
    # Home's plan limit after a downgrade) never blocks, so existing
    # historical events keep rendering with their original category/colour.
    if body.label_id is not None and body.label_id != event.label_id:
        new_label = await db.scalar(
            select(CalendarEventLabel).where(
                CalendarEventLabel.id == body.label_id,
                CalendarEventLabel.group_id == home_id,
                CalendarEventLabel.is_active.is_(True),
            )
        )
        if new_label is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That label could not be found")
        _require_label_selectable(await _label_access(db, home_id), body.label_id)

    requested_members = sorted(set(body.member_ids + [event.created_by]))
    if is_personal_calendar and set(requested_members) != {event.created_by}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Events on your Personal Calendar can't be assigned to other members.",
        )
    if requested_members:
        rows = (
            await db.scalars(
                select(Membership.user_id).where(
                    Membership.group_id == home_id,
                    Membership.removed_at.is_(None),
                    Membership.user_id.in_(requested_members),
                )
            )
        ).all()
        if set(rows) != set(requested_members):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "A selected member is invalid",
            )

    previous_member_ids = {
        row.user_id
        for row in (
            await db.scalars(
                select(CalendarEventMember)
                .where(CalendarEventMember.event_id == event.id)
                .with_for_update()
            )
        ).all()
    }

    # Transition-safe shared-event enforcement (same philosophy as Calendar's
    # own downgrade rule and household_routines' scope-transition check —
    # preserve existing paid state, block only *new* growth into it):
    # introducing any participant that wasn't already on the event — whether
    # that turns a personal event into a shared one, grows an already-shared
    # event, or swaps one participant for another — requires
    # events.shared.enabled. Retaining the exact same participant set is never
    # blocked by this check. Note that on a Free Home the shared Home calendar
    # is read-only (Phase 2C, see _calendar_access), so an event on it is
    # refused earlier, by _require_calendar_writable, for *every* edit —
    # including editing other fields and removing participants. This check is
    # then the second line of defence for any calendar that is writable.
    genuinely_new_participants = set(requested_members) - previous_member_ids
    if genuinely_new_participants and len(requested_members) > 1:
        await require_entitlement(db, home_id, "events.shared.enabled")

    # A successful, meaningful change is the only thing that may advance
    # last-edited metadata. This includes participant, label, reminder and
    # description changes even when they do not send the higher-signal event
    # update notification below.
    material_change = (
        event.title != " ".join(body.title.strip().split())
        or event.description != body.description
        or event.start_at != start_at
        or event.end_at != end_at
        or event.is_all_day != body.is_all_day
        or event.location_text != location.text
        or event.location_snapshot != location.snapshot
        or event.timezone != body.timezone
        or event.label_id != body.label_id
        or event.reminder_minutes != body.reminder_minutes
        or event.recurrence != body.recurrence
        or event.recurrence_interval != body.recurrence_interval
        or event.recurrence_until != body.recurrence_until
        or event.recurrence_end_date != recurrence_end_date
        or event.recurrence_count != body.recurrence_count
        or set(requested_members) != previous_member_ids
    )
    notification_change = (
        event.title != " ".join(body.title.strip().split())
        or event.start_at != start_at
        or event.end_at != end_at
        or event.is_all_day != body.is_all_day
        or event.location_text != location.text
        or event.timezone != body.timezone
        or event.recurrence != body.recurrence
        or event.recurrence_interval != body.recurrence_interval
        or event.recurrence_until != body.recurrence_until
        or event.recurrence_end_date != recurrence_end_date
        or event.recurrence_count != body.recurrence_count
    )

    if not material_change:
        label = await db.get(CalendarEventLabel, event.label_id) if event.label_id else None
        calendar_colors = await _calendar_color_map(db, event.group_id)
        return _occurrence(
            event,
            _own_occurrence(event),
            label,
            sorted(previous_member_ids),
            calendar_colors.get(event.calendar_id, DEFAULT_LABEL_COLOUR_HEX),
        )

    event.title = " ".join(body.title.strip().split())
    event.description = body.description
    event.start_at = start_at
    event.end_at = end_at
    event.is_all_day = body.is_all_day
    event.timezone = body.timezone
    event.location_text = location.text
    event.location_snapshot = location.snapshot
    event.label_id = body.label_id
    event.reminder_minutes = body.reminder_minutes
    event.recurrence = body.recurrence
    event.recurrence_interval = body.recurrence_interval
    event.recurrence_until = body.recurrence_until
    event.recurrence_end_date = recurrence_end_date
    event.recurrence_count = body.recurrence_count
    event.last_edited_by = auth.user.id
    event.version += 1

    await db.execute(delete(CalendarEventMember).where(CalendarEventMember.event_id == event.id))
    for user_id in requested_members:
        db.add(CalendarEventMember(group_id=home_id, event_id=event.id, user_id=user_id))

    await _record_activity(db, event, auth.user.id, "event.updated", "updated this event")
    audit(db, request, "calendar.event.updated", auth.user.id, home_id, "event", event.id)

    new_member_ids = set(requested_members) - previous_member_ids
    removed_member_ids = previous_member_ids - set(requested_members)
    unchanged_member_ids = set(requested_members) & previous_member_ids
    await _notify_members_added(
        db, settings, event, auth.user.id, auth.user.display_name, new_member_ids, event.version
    )
    await _notify_members_removed(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        removed_member_ids,
        event.version,
    )
    if notification_change:
        await _notify_members_event_updated(
            db,
            settings,
            event,
            auth.user.id,
            auth.user.display_name,
            unchanged_member_ids
            | (await home_viewer_ids_for_event(db, event) - set(requested_members)),
            event.version,
        )
        await notify_calendar_share_recipients(
            db,
            settings,
            event,
            actor_user_id=auth.user.id,
            actor_name=auth.user.display_name,
            action="updated",
            version_marker=event.version,
        )

    # Whole-series edit + existing exceptions (Phase 6): a valid exception
    # (still referring to an occurrence the — possibly just-changed —
    # recurrence rule genuinely still generates) is preserved as-is. One
    # that no longer corresponds to any canonical occurrence under the new
    # rule (e.g. recurrence pattern/interval/count/until shrank past it)
    # is deleted deterministically rather than left as stale, orphaned
    # data a future expand_occurrences call would simply never look up.
    stale_exceptions = (
        await db.scalars(
            select(CalendarEventException).where(CalendarEventException.event_id == event.id)
        )
    ).all()
    for exception in stale_exceptions:
        if not is_canonical_occurrence(event, exception.occurrence_start):
            await db.delete(exception)

    await db.commit()
    # Async SQLAlchemy expires every attribute on commit; touching one
    # without an explicit refresh first (updated_at, server-computed via
    # onupdate=func.now()) can fail with MissingGreenlet rather than
    # silently lazy-loading the way sync SQLAlchemy would. Explicit refresh
    # is the correct async-safe way to read it back.
    await db.refresh(event)
    if selected is not None:
        await location_service.record_selection_saved(settings)

    label = await db.get(CalendarEventLabel, event.label_id) if event.label_id else None
    calendar_color = (
        event_calendar.color if event_calendar is not None else DEFAULT_LABEL_COLOUR_HEX
    )
    return _occurrence(event, _own_occurrence(event), label, requested_members, calendar_color)


@router.delete("/{home_id}/events/{event_id}", status_code=204)
async def delete_event(
    home_id: uuid.UUID,
    event_id: uuid.UUID,
    request: Request,
    scope: EventMutationScope = Query(default="series"),
    occurrence_start: datetime | None = Query(default=None),
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    await require_capability(home_id, Capability.calendar_delete, auth, db)
    if scope != "series" and occurrence_start is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "occurrence_start is required when scope is 'occurrence' or 'future'",
        )
    if occurrence_start is not None and occurrence_start.tzinfo is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "occurrence_start must include a UTC offset",
        )
    event = await db.scalar(
        select(CalendarEvent)
        .where(
            CalendarEvent.id == event_id,
            CalendarEvent.group_id == home_id,
            CalendarEvent.deleted_at.is_(None),
            # calendar_delete alone has no ownership tier server-side (any
            # member holding it may delete any *shared* event) — but that
            # must never reach into another member's Personal Calendar. See
            # _personal_calendar_visibility_filter.
            _personal_calendar_visibility_filter(home_id, auth.user.id),
        )
        .with_for_update()
    )
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That event could not be found")
    event_calendar = await db.get(HomeCalendar, event.calendar_id)
    if event_calendar is None or event_calendar.owner_user_id is None:
        access = await _calendar_access(db, home_id)
        _require_calendar_writable(access, event.calendar_id)

    if scope != "series":
        if event.recurrence == RecurrencePattern.none:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This event does not repeat")
        assert occurrence_start is not None
        if not is_canonical_occurrence(event, occurrence_start):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "That occurrence does not belong to this recurring event",
            )
        if scope == "occurrence":
            await _delete_single_occurrence(db, request, event, auth, settings, occurrence_start)
            return
        # scope == "future". Deleting from the very first occurrence has no
        # history left to preserve — equivalent to deleting the whole
        # series, so fall through to that path instead of leaving a dead,
        # occurrence-less row behind.
        canonical = canonical_occurrences_up_to(event, occurrence_start)
        if len(canonical) > 1:
            await _delete_future_occurrences(
                db, request, event, auth, settings, occurrence_start, canonical[-2]
            )
            return

    member_ids = {
        row.user_id
        for row in (
            await db.scalars(
                select(CalendarEventMember).where(CalendarEventMember.event_id == event.id)
            )
        ).all()
    }
    visible_member_ids = await home_viewer_ids_for_event(db, event)
    event.deleted_at = datetime.now(UTC)
    event.deleted_by = auth.user.id
    event.last_edited_by = auth.user.id
    await _record_activity(db, event, auth.user.id, "event.deleted", "deleted this event")
    audit(db, request, "calendar.event.deleted", auth.user.id, home_id, "event", event.id)
    # Whole-series delete: no exception can produce an effective event for
    # a deleted parent (expand_occurrences/next_occurrence_on_or_after
    # never even query a deleted CalendarEvent — every consumer already
    # filters deleted_at IS NULL first), so existing exception rows for it
    # become permanently inert. Deleted outright here rather than left as
    # orphaned data with no live parent that could ever read them again.
    await db.execute(
        delete(CalendarEventException).where(CalendarEventException.event_id == event.id)
    )
    await _notify_members_event_cancelled(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        visible_member_ids | member_ids,
    )
    await notify_calendar_share_recipients(
        db,
        settings,
        event,
        actor_user_id=auth.user.id,
        actor_name=auth.user.display_name,
        action="cancelled",
    )
    await db.commit()


async def _delete_single_occurrence(
    db: AsyncSession,
    request: Request,
    event: CalendarEvent,
    auth: AuthContext,
    settings: Settings,
    occurrence_start: datetime,
) -> None:
    """ "Delete this occurrence": an excluded-occurrence exception, never a
    mutation of the base recurrence rule — see Phase D. Idempotent under
    retry (ON CONFLICT DO UPDATE, same is_deleted=True result either way)."""
    await db.execute(
        pg_insert(CalendarEventException)
        .values(
            group_id=event.group_id,
            event_id=event.id,
            occurrence_start=occurrence_start,
            is_deleted=True,
            created_by=auth.user.id,
            last_edited_by=auth.user.id,
        )
        .on_conflict_do_update(
            constraint="uq_event_exception_occurrence",
            set_={"is_deleted": True, "last_edited_by": auth.user.id},
        )
    )
    member_ids = {
        row.user_id
        for row in (
            await db.scalars(
                select(CalendarEventMember).where(CalendarEventMember.event_id == event.id)
            )
        ).all()
    }
    visible_member_ids = await home_viewer_ids_for_event(db, event)
    await _record_activity(
        db, event, auth.user.id, "event.occurrence_deleted", "deleted one occurrence"
    )
    audit(
        db,
        request,
        "calendar.event.occurrence_deleted",
        auth.user.id,
        event.group_id,
        "event",
        event.id,
    )
    await _notify_members_event_cancelled(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        visible_member_ids | member_ids,
        scope_note="this occurrence only",
        idempotency_suffix=f":{occurrence_start.isoformat()}",
    )
    await db.commit()


async def _delete_future_occurrences(
    db: AsyncSession,
    request: Request,
    event: CalendarEvent,
    auth: AuthContext,
    settings: Settings,
    occurrence_start: datetime,
    last_kept_start: datetime,
) -> None:
    """ "Delete this and future occurrences": truncate the series to end
    immediately after `last_kept_start` — history preserved, nothing after
    the selected occurrence ever generates again. No new event row is
    created (unlike the edit-scope future split): there is nothing to
    continue. Exceptions at/after the cut are removed — they can never
    produce an effective occurrence again once the series no longer
    reaches them, so leaving them would just be inert stale data."""
    # Compute the new recurrence_count BEFORE truncating — truncating first
    # would mutate the very state canonical_occurrences_up_to reads,
    # potentially cutting this walk off before it ever reaches
    # occurrence_start.
    if event.recurrence_count is not None:
        canonical = canonical_occurrences_up_to(event, occurrence_start)
        event.recurrence_count = len(canonical) - 1
    _truncate_series_after(event, last_kept_start)
    event.last_edited_by = auth.user.id
    event.version += 1

    await db.execute(
        delete(CalendarEventException).where(
            CalendarEventException.event_id == event.id,
            CalendarEventException.occurrence_start >= occurrence_start,
        )
    )

    member_ids = {
        row.user_id
        for row in (
            await db.scalars(
                select(CalendarEventMember).where(CalendarEventMember.event_id == event.id)
            )
        ).all()
    }
    visible_member_ids = await home_viewer_ids_for_event(db, event)
    await _record_activity(
        db,
        event,
        auth.user.id,
        "event.future_deleted",
        "deleted this and future occurrences",
    )
    audit(
        db,
        request,
        "calendar.event.future_deleted",
        auth.user.id,
        event.group_id,
        "event",
        event.id,
    )
    await _notify_members_event_cancelled(
        db,
        settings,
        event,
        auth.user.id,
        auth.user.display_name,
        visible_member_ids | member_ids,
        scope_note="this and future occurrences",
        idempotency_suffix=f":future:{occurrence_start.isoformat()}",
    )
    await db.commit()


@router.get("/{home_id}/events/{event_id}/activity", response_model=list[EventActivityResponse])
async def event_activity(
    home_id: uuid.UUID,
    event_id: uuid.UUID,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[EventActivityResponse]:
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    visibility_filters = [
        CalendarEvent.id == event_id,
        CalendarEvent.group_id == home_id,
        CalendarEvent.deleted_at.is_(None),
        # Unconditional — see _personal_calendar_visibility_filter.
        _personal_calendar_visibility_filter(home_id, auth.user.id),
    ]
    if Capability.calendar_view_all not in capabilities:
        visibility_filters.append(
            or_(
                CalendarEvent.created_by == auth.user.id,
                CalendarEvent.id.in_(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == auth.user.id
                    )
                ),
            )
        )
    visible = await db.scalar(select(CalendarEvent.id).where(*visibility_filters))
    if visible is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That event could not be found")
    rows = (
        await db.scalars(
            select(CalendarEventActivity)
            .where(
                CalendarEventActivity.group_id == home_id,
                CalendarEventActivity.event_id == event_id,
            )
            .order_by(CalendarEventActivity.created_at.desc())
            .limit(100)
        )
    ).all()
    return [
        EventActivityResponse(
            id=row.id,
            action=row.action,
            summary=row.summary,
            actor_user_id=row.actor_user_id,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get("/{home_id}/summary", response_model=HomeSummaryResponse)
async def home_summary(
    home_id: uuid.UUID,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
) -> HomeSummaryResponse:
    membership = await require_capability(home_id, Capability.calendar_view, auth, db)
    capabilities = await capabilities_for(db, membership)
    now = datetime.now(UTC)
    primary_calendar = await db.scalar(
        select(HomeCalendar).where(
            HomeCalendar.group_id == home_id,
            HomeCalendar.is_primary.is_(True),
        )
    )
    home_timezone = ZoneInfo(primary_calendar.timezone if primary_calendar else "Europe/London")
    local_today = now.astimezone(home_timezone).date()
    local_day_start = datetime.combine(local_today, datetime.min.time(), tzinfo=home_timezone)
    day_start = local_day_start.astimezone(UTC)
    day_end = (local_day_start + timedelta(days=1)).astimezone(UTC)

    labels = await _label_map(db, home_id)
    calendar_colors = await _calendar_color_map(db, home_id)
    # Unconditional — see _personal_calendar_visibility_filter.
    visibility_filters = [_personal_calendar_visibility_filter(home_id, auth.user.id)]
    if Capability.calendar_view_all not in capabilities:
        visibility_filters.append(
            or_(
                CalendarEvent.created_by == auth.user.id,
                CalendarEvent.id.in_(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == auth.user.id
                    )
                ),
            )
        )
    # Recurring occurrences must come from the one canonical effective-
    # occurrence path (expand_occurrences/next_occurrence_on_or_after) —
    # querying CalendarEvent.start_at/end_at directly, as this endpoint
    # used to, only ever sees a recurring series' FIRST occurrence (its
    # base row's own stored start/end); a recurring event whose first
    # occurrence isn't today would never appear here at all, and any
    # occurrence exception (moved/overridden/deleted) would be silently
    # ignored. See docs completion report for the pre-existing gap this
    # closes — Home must see exactly what Calendar/Coming Up/reminders/
    # briefing already do.
    today_candidate_rows = (
        await db.scalars(
            select(CalendarEvent).where(
                CalendarEvent.group_id == home_id,
                CalendarEvent.deleted_at.is_(None),
                recurrence_candidate_filter(day_start, day_end),
                *visibility_filters,
            )
        )
    ).all()
    today_exceptions = await load_exceptions(db, [event.id for event in today_candidate_rows])
    member_map = await _event_members_map(db, [event.id for event in today_candidate_rows])
    today_effective: list[tuple[CalendarEvent, EffectiveOccurrence]] = []
    for event in today_candidate_rows:
        exceptions = today_exceptions.get(event.id, {})
        for effective in expand_occurrences(event, day_start, day_end, exceptions):
            if effective.is_all_day and not all_day_occurrence_covers_date(effective, local_today):
                continue
            today_effective.append((event, effective))
    today_effective.sort(key=lambda pair: pair[1].start_at)
    today_events = [
        _occurrence(
            event,
            effective,
            labels.get(effective.label_id) if effective.label_id else None,
            member_map.get(event.id, []),
            calendar_colors.get(effective.calendar_id, DEFAULT_LABEL_COLOUR_HEX),
        )
        for event, effective in today_effective[:20]
    ]

    next_candidate_rows = (
        await db.scalars(
            select(CalendarEvent).where(
                CalendarEvent.group_id == home_id,
                CalendarEvent.deleted_at.is_(None),
                upcoming_candidate_filter(now),
                *visibility_filters,
            )
        )
    ).all()
    next_exceptions = await load_exceptions(db, [event.id for event in next_candidate_rows])
    next_member_map = await _event_members_map(db, [event.id for event in next_candidate_rows])
    next_candidates: list[tuple[CalendarEvent, EffectiveOccurrence]] = []
    for event in next_candidate_rows:
        exceptions = next_exceptions.get(event.id, {})
        next_effective_or_none = next_occurrence_on_or_after(event, now, exceptions)
        if next_effective_or_none is not None:
            next_candidates.append((event, next_effective_or_none))
    next_candidates.sort(key=lambda pair: pair[1].start_at)
    next_event = None
    if next_candidates:
        next_event_row, next_effective = next_candidates[0]
        next_event = _occurrence(
            next_event_row,
            next_effective,
            labels.get(next_effective.label_id) if next_effective.label_id else None,
            next_member_map.get(next_event_row.id, []),
            calendar_colors.get(next_effective.calendar_id, DEFAULT_LABEL_COLOUR_HEX),
        )

    pending_count = None
    if Capability.members_invite in await capabilities_for(db, membership):
        pending_count = await db.scalar(
            select(func.count())
            .select_from(Invitation)
            .where(
                Invitation.group_id == home_id,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > now,
            )
        )
    member_count = await db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.group_id == home_id, Membership.removed_at.is_(None))
    )
    home = await db.get(Group, home_id)
    assert home is not None
    return HomeSummaryResponse(
        home_name=home.name,
        member_count=member_count or 0,
        pending_invitations=pending_count,
        today_events=today_events,
        next_event=next_event,
    )
