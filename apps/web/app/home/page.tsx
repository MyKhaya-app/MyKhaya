"use client";

import Link from "next/link";
import { Children, Fragment, useEffect, useState } from "react";
import {
  Bell,
  CalendarPlus,
  Car,
  Check,
  ChevronRight,
  ClipboardList,
  Gift,
  ListChecks,
  Lock,
  UserPlus,
  UtensilsCrossed,
  WalletCards,
} from "lucide-react";
import type {
  BirthdayEntry,
  EventOccurrence,
  HomeSummary,
  Member,
  Reminder,
  Routine,
  User,
} from "@mykhaya/shared-types";
import { api } from "@mykhaya/api-client";
import { AppShellContent } from "@/components/app-shell";
import { Avatar, AvatarStack, memberColour } from "@/components/avatar";
import { participantsForEvent } from "@/components/avatar-stack-logic";
import { isStandalone } from "@/components/install-prompt";
import { useDesktopShellActive, useWideDesktopShellActive } from "@/components/use-desktop-shell";
import { dueNudgeCount } from "@/components/use-due-nudge-count";
import {
  HomeGlance,
  HomeHouseholdLists,
  HomeThisWeek,
  NowLine,
  glanceTiles,
  householdItemsToGet,
  loadHouseholdLists,
  loadWeek,
  nowLineIndex,
  useMinuteClock,
  useOncePerHome,
} from "./home-desktop";
import { canAddMember } from "@/components/member-entitlement-logic";
import { MealPlansTodayCard } from "@/components/meal-plans-today-card";
import { subscribeToPush } from "@/components/push-subscribe";
import { featureEnabled, useHomeAccess } from "@/components/home-access";
import { useActiveHome } from "@/components/use-active-home";
import {
  birthdayDateLabel,
  daysUntilThisYear,
  isBirthdayThisMonthAndUpcoming,
  upcomingBirthdayIcon,
  upcomingBirthdayLabel,
} from "./birthday-utils";
import { dueCountdownSuffix, nudgeCardDateLabel } from "./routine-utils";
import { HomeHeroDate } from "./home-hero-date";
import { Logo } from "@/components/logo";
import { useAppTheme, useThemePresentation } from "@/components/themes/app-theme";
import { useDaysUntil } from "@/components/themes/seasonal-countdown";
import { SeasonalWelcome } from "@/components/themes/seasonal-welcome";
import { CountryReminder } from "@/components/country-reminder";
import {
  FALLBACK_TIMEZONE,
  calendarDateAfter,
  dateKey,
  eventDateBounds,
  isEventStillUpcoming,
  zonedTimeToUtc,
  zonedToday,
} from "../calendar/calendar-utils";

function eventClock(value: string, timezone: string) {
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: timezone,
  }).format(new Date(value));
}

function eventTime(event: EventOccurrence) {
  if (event.is_all_day) return "All day";
  return eventClock(event.start_at, event.timezone);
}

function eventDateStack(value: string, timezone: string, isAllDay = false) {
  const date = new Date(value);
  const dateTimeZone = isAllDay ? "UTC" : timezone;
  return {
    weekday: new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: dateTimeZone }).format(date),
    day: new Intl.DateTimeFormat("en-GB", { day: "numeric", timeZone: dateTimeZone }).format(date),
    month: new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: dateTimeZone }).format(date),
  };
}

// The backend answers "next N occurrences on/after a cursor" per source
// (Home + each externally shared calendar) with no future-date horizon —
// see calendar_occurrences.upcoming_candidate_filter/next_occurrence_on_or_after.
// Home's cursor is the next local midnight in the primary Home calendar
// timezone, so events represented by Today are not duplicated here.
// UPCOMING_FETCH_LIMIT asks for more than the 3 ultimately shown so the
// Home-specific date filter still has enough candidates.
const UPCOMING_FETCH_LIMIT = 8;

async function fetchUpcomingCandidates(
  homeId: string,
  onPrimaryTimezone?: (timeZone: string) => void,
): Promise<EventOccurrence[]> {
  const calendarRows = await api.listCalendars(homeId).catch(() => null);
  const primaryTimezone = calendarRows?.items.find((calendar) => calendar.is_primary)?.timezone;
  if (primaryTimezone) onPrimaryTimezone?.(primaryTimezone);
  const homeTimezone = primaryTimezone ?? FALLBACK_TIMEZONE;
  const tomorrowKey = calendarDateAfter(dateKey(zonedToday(homeTimezone)), 1);
  const [year, month, day] = tomorrowKey.split("-").map(Number);
  const after = zonedTimeToUtc(year!, month!, day!, 0, 0, homeTimezone).toISOString();
  const [homeUpcoming, shares] = await Promise.all([
    api.listUpcomingEvents(homeId, { after, limit: UPCOMING_FETCH_LIMIT }),
    api.sharedCalendars().catch(() => ({ items: [] })),
  ]);
  const sharedUpcomingLists = await Promise.all(
    shares.items.map((share) =>
      api
        .listUpcomingSharedEvents(share.id, { after, limit: UPCOMING_FETCH_LIMIT })
        .then((response) =>
          response.items.map(
            (item): EventOccurrence => ({
              ...item,
              share_id: share.id,
              share_permission: share.permission,
              shared_by_home_name: share.source_group_name,
            }),
          ),
        )
        .catch(() => []),
    ),
  );
  return [...homeUpcoming.items, ...sharedUpcomingLists.flat()].filter(
    (event) => eventDateBounds(event, homeTimezone).startKey >= tomorrowKey,
  );
}

function compareUpcoming(left: EventOccurrence, right: EventOccurrence): number {
  const startDifference = new Date(left.start_at).getTime() - new Date(right.start_at).getTime();
  return (
    startDifference ||
    Number(right.is_all_day) - Number(left.is_all_day) ||
    left.start_at.localeCompare(right.start_at) ||
    left.title.localeCompare(right.title) ||
    left.occurrence_id.localeCompare(right.occurrence_id)
  );
}

function eventTiming(event: EventOccurrence) {
  const bounds = eventDateBounds(event, event.timezone);
  const multiDay = bounds.startKey !== bounds.endKey;
  const startTime = eventTime(event);
  const startsAtMidnight = startTime === "00:00";
  const effectivelyAllDay = event.is_all_day || startsAtMidnight;
  if (!multiDay) {
    return {
      leading: event.is_all_day ? "All day" : `${startTime}–${eventClock(event.end_at, event.timezone)}`,
      ending: null,
    };
  }

  const end = event.is_all_day
    ? eventDateStack(`${bounds.endKey}T00:00:00.000Z`, "UTC", true)
    : eventDateStack(event.end_at, event.timezone);
  return {
    leading: effectivelyAllDay ? "Multi-day" : `${startTime} →`,
    ending: `Ends ${end.weekday} ${end.day} ${end.month}${effectivelyAllDay ? "" : ` · ${eventClock(event.end_at, event.timezone)}`}`,
  };
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

// An empty day is good news, not a report of zero rows — rotated so the
// app doesn't repeat itself. Stable within a day rather than re-randomised
// on every render. See docs/design/visual-identity.md.
const TODAY_EMPTY_STATES = [
  { icon: "🌿", text: "Your day's looking nice and calm." },
  { icon: "✨", text: "Nothing planned just yet." },
  { icon: "☀️", text: "Enjoy the quieter day." },
];
function todayEmptyState() {
  const dayOfYear = Math.floor(
    (Date.now() - new Date(new Date().getFullYear(), 0, 0).getTime()) / 86_400_000,
  );
  return TODAY_EMPTY_STATES[dayOfYear % TODAY_EMPTY_STATES.length]!;
}

function notificationsSupported() {
  return typeof window !== "undefined" && "Notification" in window;
}

// Warm, family-organiser phrasing rather than a system-generated alert — rotated by
// day of year so it's stable within a day but varies day to day, matching
// TODAY_EMPTY_STATES below. See docs/design/visual-identity.md.
const BIRTHDAY_TODAY_PHRASES = [
  (name: string) => `🎉 Today we're celebrating ${name}.`,
  (name: string) => `🎂 Don't forget… it's ${name}'s birthday today.`,
  (name: string) => `🎈 Today's a special day. It's ${name}'s birthday.`,
];

function dayOfYear() {
  return Math.floor(
    (Date.now() - new Date(new Date().getFullYear(), 0, 0).getTime()) / 86_400_000,
  );
}

function birthdayTodayPhrase(name: string) {
  return BIRTHDAY_TODAY_PHRASES[dayOfYear() % BIRTHDAY_TODAY_PHRASES.length]!(name);
}


function EventRow({
  event,
  members,
  leading,
  ending,
}: {
  event: EventOccurrence;
  members: Member[];
  leading: React.ReactNode;
  ending?: string | null;
}) {
  const [firstMember] = members;
  return (
    <Link className="home-event-row" href="/calendar">
      <span
        className="home-event-colour"
        style={{
          background: firstMember
            ? memberColour(firstMember.user_id, firstMember.colour)
            : "var(--colour-sage)",
        }}
        aria-hidden="true"
      />
      <span className="home-event-leading">{leading}</span>
      <span className="home-event-copy">
        <strong>{event.title}</strong>
        {event.location_text && <small>{event.location_text}</small>}
        {ending && <small>{ending}</small>}
      </span>
      {members.length > 0 ? (
        <AvatarStack people={members} size="sm" />
      ) : (
        <span className="home-event-avatar-placeholder" aria-hidden="true" />
      )}
    </Link>
  );
}

// A row within "Around the house" that sizes its own columns to however
// many shortcuts actually render into it (children are conditional on
// entitlements/feature flags) — so a row never shows a blank placeholder
// tile, and adding/removing a shortcut from either row doesn't require any
// layout math elsewhere. Generic over the number of shortcuts, not tied to
// any specific one.
function QuickActionsRow({ children }: { children: React.ReactNode }) {
  const items = Children.toArray(children).filter(Boolean);
  if (items.length === 0) return null;
  return <div className={`quick-actions-row quick-actions-row-${items.length}`}>{items}</div>;
}

export default function HomePage() {
  // Around the House is a permanent Home capability presented on exactly
  // one surface at a time: this Home card on mobile/native, or the
  // persistent desktop Around the House dock (AroundHouseDock, mounted by
  // AppShell) on the browser desktop/tablet shell — never both, to avoid
  // duplicating the same shortcuts. See docs/design/layout-and-navigation.md.
  const desktopShellActive = useDesktopShellActive();
  // Browser, 1280px and wider: the desktop layer's glance tiles, This week,
  // Today's meals, Household lists and the Today card's Now line
  // (home-desktop.tsx). Nothing it adds renders or loads otherwise.
  const desktopLayer = useWideDesktopShellActive();
  // Theme slots (registry.tsx). Classic supplies none of the optional ones,
  // so Classic's Home renders exactly as before.
  const { logoSrc, HomeHeroDecoration, greenFieldClass, GreetingMark, homeCountdown } =
    useThemePresentation();
  const { timezone: themeTimezone } = useAppTheme();
  // A theme countdown counts in the household's timezone: the primary Home
  // calendar's (as Coming up uses), read from the request Home already
  // makes. Without one, the person's effective timezone the theme was
  // evaluated in.
  const [calendarTimezone, setCalendarTimezone] = useState<string | null>(null);
  const homeTimezone = calendarTimezone ?? themeTimezone ?? FALLBACK_TIMEZONE;
  const countdown = useDaysUntil(homeCountdown?.target, homeTimezone);
  const [user, setUser] = useState<User | null>(null);
  const [summary, setSummary] = useState<HomeSummary | null>(null);
  const [upcoming, setUpcoming] = useState<EventOccurrence[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [birthdays, setBirthdays] = useState<BirthdayEntry[]>([]);
  const [routines, setRoutines] = useState<Routine[]>([]);
  const [reminders, setReminders] = useState<Reminder[]>([]);
  // Whether both Nudges requests answered (the glance tile shows no count
  // rather than a zero that might be wrong), and whether the calendar
  // requests have settled (so This week uses the Home's real timezone).
  const [nudgesLoaded, setNudgesLoaded] = useState(false);
  const [calendarSettled, setCalendarSettled] = useState(false);
  const [todoExpanded, setTodoExpanded] = useState(false);
  const [error, setError] = useState("");
  const [notifPermission, setNotifPermission] = useState<NotificationPermission | null>(null);
  const { activeHomeId, activeHome } = useActiveHome();
  const showCountdown = Boolean(homeCountdown && activeHome) && countdown !== null;
  // Plan, entitlement and module state come from the shell's shared, per-Home
  // cached access (never from per-page defaults corrected after mount): until
  // it resolves for the *current* Home every flag is false, so nothing is
  // shown as available — or carried over from the previous Home.
  const { access } = useHomeAccess();
  const homeBilling = access.state === "ready" ? access.value.billing : null;
  const homeFeatures = access.state === "ready" ? access.value.features : undefined;
  const calendarEnabled = featureEnabled(homeFeatures, "calendar");
  const mealsFeatureOn = featureEnabled(homeFeatures, "meals");
  const listsFeatureOn = featureEnabled(homeFeatures, "shopping");
  const wishlistsFeatureOn = featureEnabled(homeFeatures, "wish_lists");
  const nudgesFeatureOn = featureEnabled(homeFeatures, "nudges");
  const canInviteMore = homeBilling ? canAddMember(homeBilling.member_usage) : false;
  const mealsEnabled = homeBilling?.meals_enabled === true;
  const listsEnabled = homeBilling?.lists_enabled === true;
  const wishlistsEnabled = homeBilling?.wishlists_enabled === true;
  const nudgesEntitled = homeBilling?.nudges_enabled === true;
  const budgetEnabled = homeBilling?.budget_enabled === true;
  const drivewayEnabled = homeBilling?.driveway_enabled === true;

  useEffect(() => {
    api
      .me()
      .then(setUser)
      .catch(() => setUser(null));
    if (notificationsSupported()) setNotifPermission(Notification.permission);
  }, []);

  useEffect(() => {
    if (!activeHomeId) return;
    setError("");
    setCalendarTimezone(null);
    setNudgesLoaded(false);
    setCalendarSettled(false);
    api
      .birthdays(activeHomeId)
      .then((response) => setBirthdays(response.items))
      .catch(() => setBirthdays([]));
    // Member roster is only used for display (event participant avatars) —
    // its own membership-gated read (Capability.members_view) isn't held by
    // every relationship (e.g. a Child), and that must never block or
    // error out the rest of the dashboard: fetched independently, degrading
    // to an empty list rather than joining the featureMatrix chain below.
    api
      .members(activeHomeId)
      .then(setMembers)
      .catch(() => setMembers([]));
    api
      .featureMatrix(activeHomeId)
      .then(async (matrix) => {
        const enabled = matrix.features.some(
          (feature) => feature.feature === "calendar" && feature.enabled,
        );
        const nudgesEnabled = matrix.features.some(
          (feature) => feature.feature === "nudges" && feature.enabled,
        );
        if (!enabled && !nudgesEnabled) {
          setSummary(null);
          setUpcoming([]);
          setRoutines([]);
          setCalendarSettled(true);
          return;
        }
        // Calendar visibility (Capability.calendar_view) is parent-configured
        // per Child and legitimately absent for some members — that is an
        // expected, not-visible-to-me outcome, not a page-level failure, so
        // it degrades this one section rather than rejecting into `error`.
        const calendarData = enabled
          ? await Promise.all([
              api.homeSummary(activeHomeId),
              fetchUpcomingCandidates(activeHomeId, setCalendarTimezone),
            ]).catch(() => null)
          : null;
        if (calendarData) {
          const [homeSummary, upcomingRows] = calendarData;
          setSummary(homeSummary);
          // Deliberately no "already shown in Today" exclusion here — Today
          // and Coming Up answer different questions (Today: everything
          // today, past and future; Coming Up: the next 3 events from this
          // exact moment) and are expected to overlap on a day that still
          // has events left to come. Filtering by isEventStillUpcoming alone
          // is also what makes the two never disagree with each other:
          // excluding "already in Today" previously hid every one of
          // today's remaining events from Coming Up too, since Today lists
          // the whole day, not just its past.
          setUpcoming(
            Array.from(
              new Map(
                upcomingRows
                  .filter((event) => isEventStillUpcoming(event))
                  .map((event) => [event.occurrence_id, event]),
              ).values(),
            )
              .sort(compareUpcoming)
              .slice(0, 3),
          );
        } else {
          setSummary(null);
          setUpcoming([]);
        }
        const [routineData, reminderData] = nudgesEnabled
          ? await Promise.all([
              api.routines(activeHomeId, { home: true }).catch(() => null),
              api.reminders(activeHomeId, { home: true }).catch(() => null),
            ])
          : [null, null];
        setRoutines(routineData?.items ?? []);
        setReminders(reminderData?.items ?? []);
        setNudgesLoaded(routineData !== null && reminderData !== null);
        setCalendarSettled(true);
        setTodoExpanded(false);
      })
      .catch((reason: Error) => {
        setError(reason.message);
        setCalendarSettled(true);
      });
  }, [activeHomeId]);

  // Reuses GET /groups/{id}/members' existing display_name ordering (members
  // is already fetched once, in that order, for the whole Home) rather than
  // inventing a new order — same list, just filtered per event, so it's
  // always deterministic and never depends on event.member_ids' own order.
  function membersForEvent(memberIds: string[]) {
    return participantsForEvent(members, memberIds);
  }

  async function enableNotifications() {
    if (!notificationsSupported()) return;
    const result = await subscribeToPush();
    setNotifPermission(typeof Notification !== "undefined" ? Notification.permission : null);
    if (!result.ok && result.reason === "error") {
      setError("Could not enable notifications on this device. Please try again.");
    }
  }

  async function completeRoutine(routine: Routine) {
    if (!activeHomeId || !routine.home_occurrence_date || routine.home_completed_at) return;
    const previous = routines;
    const completedAt = new Date().toISOString();
    setRoutines((current) =>
      current.map((item) =>
        item.id === routine.id
          ? {
              ...item,
              home_completed_at: completedAt,
              home_completed_by_user_id: user?.id ?? null,
              home_completed_by_display_name: user?.display_name ?? "You",
            }
          : item,
      ),
    );
    try {
      await api.completeRoutine(activeHomeId, routine.id, routine.home_occurrence_date);
    } catch (cause) {
      setRoutines(previous);
      setError((cause as Error).message);
    }
  }

  async function completeReminder(reminder: Reminder) {
    if (!activeHomeId || !reminder.home_occurrence_date || reminder.home_completed_at) return;
    const previous = reminders;
    const completedAt = new Date().toISOString();
    setReminders((current) =>
      current.map((item) =>
        item.id === reminder.id
          ? {
              ...item,
              home_completed_at: completedAt,
              home_completed_by_user_id: user?.id ?? null,
              home_completed_by_display_name: user?.display_name ?? "You",
            }
          : item,
      ),
    );
    try {
      await api.completeReminder(activeHomeId, reminder.id, reminder.home_occurrence_date);
    } catch (cause) {
      setReminders(previous);
      setError((cause as Error).message);
    }
  }

  // Requesting push permission before the app is installed leads nowhere useful on
  // iOS Safari (Notification.requestPermission works, but there is no way to receive
  // push while the tab is closed) — so the prompt only appears once installed.
  const showNotificationPrompt =
    notificationsSupported() && notifPermission === "default" && isStandalone();
  const emptyState = todayEmptyState();
  const thisMonthBirthdays = birthdays.filter((entry) => isBirthdayThisMonthAndUpcoming(entry));
  // Only the first card tucks up into the hero (home-section-overlap). When
  // the Birthdays banner leads, it takes the overlap; otherwise the Today
  // card would be pulled up over the banner.
  const birthdaysLead = thisMonthBirthdays.length > 0;
  // Each of routines/reminders is already in its own Home priority order
  // (overdue, due today, upcoming, then completed today) — see
  // household_routines.list_routines and routers.reminders.list_reminders,
  // both built on the same select_home_occurrence priority. Merging two
  // separately-sorted lists needs its own combined sort key here, since
  // neither response exposes its internal priority number — completed items
  // always sort last, then by occurrence date, then title, so Routines and
  // Reminders interleave sensibly on one shared list rather than routines
  // always coming first.
  type TodoItem =
    | { kind: "routine"; id: string; data: Routine }
    | { kind: "reminder"; id: string; data: Reminder };
  const todoItems: TodoItem[] = [
    ...routines.map((data): TodoItem => ({ kind: "routine", id: `routine:${data.id}`, data })),
    ...reminders.map((data): TodoItem => ({ kind: "reminder", id: `reminder:${data.id}`, data })),
  ].sort((a, b) => {
    const aDone = Boolean(a.data.home_completed_at);
    const bDone = Boolean(b.data.home_completed_at);
    if (aDone !== bDone) return aDone ? 1 : -1;
    const aDate = a.data.home_occurrence_date ?? "";
    const bDate = b.data.home_occurrence_date ?? "";
    if (aDate !== bDate) return aDate < bDate ? -1 : 1;
    return a.data.title.localeCompare(b.data.title);
  });
  const visibleTodoItems = todoExpanded ? todoItems : todoItems.slice(0, 3);

  // Desktop layer data. Its two requests are made only while the layer is
  // active and the section's module is released and in the plan.
  const homeToday = dateKey(zonedToday(homeTimezone));
  const week = useOncePerHome(activeHomeId, desktopLayer && calendarEnabled && calendarSettled, (homeId) =>
    loadWeek(homeId, homeTimezone),
  );
  const householdLists = useOncePerHome(activeHomeId, desktopLayer && listsFeatureOn && listsEnabled, loadHouseholdLists);
  const now = useMinuteClock(desktopLayer);
  const tiles = glanceTiles({
    eventsToday: calendarEnabled && summary ? summary.today_events.length : null,
    nudgesDue: nudgesFeatureOn && nudgesEntitled && nudgesLoaded ? dueNudgeCount([...routines, ...reminders], homeToday) : null,
    itemsToGet: listsFeatureOn && listsEnabled && householdLists.state === "ready" ? householdItemsToGet(householdLists.value) : null,
  });
  const nowIndex = summary?.today_events ? nowLineIndex(summary.today_events, now) : 0;

  return (
    <AppShellContent>
        {/* greenFieldClass: a theme's decorative background (First Snow).
            home-hero-countdown: only while a theme countdown shows, for the
            grid heroes' extra row (styles.css, "First Snow"). */}
        <div className={`home-hero${greenFieldClass ? ` ${greenFieldClass}` : ""}${showCountdown ? " home-hero-countdown" : ""}`}>
          {/* Expanded native layout only (hidden elsewhere by CSS): the
              shallow one-row hero carries the Home icon and the Home name
              itself, since AppHeader collapses there. */}
          <Link className="app-header-logo home-hero-logo" href="/home" aria-label="Go to Home">
            <Logo compact src={logoSrc} />
          </Link>
          <p className="home-hero-eyebrow">{GreetingMark ? <GreetingMark /> : "🌿"} {greeting()},</p>
          <h1>{user?.display_name?.split(" ")[0] ?? "there"}</h1>
          <p className="home-hero-date">
            {activeHome
              ? <><HomeHeroDate /><span className="home-hero-home-name"> · {activeHome.name}</span></>
              : "Select a Home to continue"}
          </p>
          {showCountdown && homeCountdown && countdown !== null && <homeCountdown.Pill count={countdown} />}
          {members.length > 0 && (
            <div className="home-family-strip" aria-label="Your family">
              {/* Seasonal decoration only (aria-hidden, out of flow): see
                  .home-hero-decoration in styles.css. Classic has none. */}
              {HomeHeroDecoration && <HomeHeroDecoration />}
              {members.map((member) => (
                <Avatar
                  key={member.user_id}
                  id={member.user_id}
                  name={member.display_name}
                  colour={member.colour}
                  avatarVersion={member.avatar_version}
                  size="md"
                />
              ))}
            </div>
          )}
          {desktopLayer && <HomeGlance tiles={tiles} />}
        </div>

      {/* A seasonal welcome, shown once per person each season, on Home only
          (components/themes/seasonal-welcome.tsx). Renders nothing otherwise. */}
      <SeasonalWelcome />
      <main className="home-page">
        {error && <p className="notice error">{error}</p>}
        <CountryReminder />

        {(() => {
          if (!birthdaysLead) return null;
          return (
            <section className="card home-section home-section-overlap birthday-banner">
              <div className="section-heading">
                <h2>
                  <Gift size={18} aria-hidden="true" /> Birthdays this month
                </h2>
              </div>
              <div className="birthday-list">
                {thisMonthBirthdays.slice(0, 5).map((entry) => {
                  const days = daysUntilThisYear(entry);
                  return (
                    <div className="birthday-row" key={`${entry.owner_type}:${entry.owner_id}`}>
                      <span className="birthday-row-icon" aria-hidden="true">
                        {upcomingBirthdayIcon(days)}
                      </span>
                      <span className="birthday-row-copy">
                        <strong>
                          {days === 0 ? birthdayTodayPhrase(entry.display_name) : entry.display_name}
                        </strong>
                        <small>
                          {birthdayDateLabel(entry)}
                          {days !== 0 && ` · ${upcomingBirthdayLabel(days)}`}
                        </small>
                      </span>
                    </div>
                  );
                })}
              </div>
            </section>
          );
        })()}

        {calendarEnabled && (
          <section
            className={`card home-section${birthdaysLead ? "" : " home-section-overlap"} home-summary-card home-today-card`}
          >
            <div className="section-heading">
              <img className="home-card-image" src="/images/home-today.svg" alt="" aria-hidden="true" />
              <h2>Today</h2>
              <Link className="tertiary home-card-action" href="/calendar">
                See all
                <ChevronRight size={20} aria-hidden="true" />
              </Link>
            </div>
            {!summary?.today_events?.length ? (
              <div className="home-empty-state">
                <p>
                  {emptyState.icon} {emptyState.text}
                </p>
                <Link className="tertiary" href="/calendar">
                  <CalendarPlus size={16} aria-hidden="true" />
                  Add an event
                </Link>
              </div>
            ) : (
              <div className="home-event-list">
                {summary.today_events.map((event, index) => (
                  <Fragment key={event.occurrence_id}>
                    {desktopLayer && index === nowIndex && <NowLine timeZone={homeTimezone} now={now} />}
                    <EventRow
                      event={event}
                      members={membersForEvent(event.member_ids)}
                      leading={eventTime(event)}
                    />
                  </Fragment>
                ))}
                {desktopLayer && nowIndex === summary.today_events.length && <NowLine timeZone={homeTimezone} now={now} />}
              </div>
            )}
          </section>
        )}

        {desktopLayer && calendarEnabled && (
          <HomeThisWeek week={week} today={homeToday} timeZone={homeTimezone} members={members} />
        )}

        {todoItems.length > 0 && (
          <section className="card home-section home-summary-card home-todo-section">
            <div className="section-heading">
              <img className="home-card-image" src="/images/home-nudges.png" alt="" aria-hidden="true" />
              <h2>Nudges</h2>
              <Link className="tertiary home-card-action" href="/settings/routines-reminders">
                See all
                <ChevronRight size={20} aria-hidden="true" />
              </Link>
            </div>
            <div className="home-routine-list" id="home-routine-list">
              {visibleTodoItems.map((item) => {
                const { data } = item;
                const completed = Boolean(data.home_completed_at);
                const href =
                  item.kind === "routine"
                    ? "/settings/routines-reminders?type=routines"
                    : "/settings/routines-reminders?type=reminders";
                const scopeLabel = data.scope === "household" ? "Household" : "Personal";
                const kindLabel = item.kind === "routine" ? "Routine" : "Reminder";
                const dueSuffix = dueCountdownSuffix(data.home_occurrence_date);
                return (
                  <div className={`home-routine-row${completed ? " is-complete" : ""}`} key={item.id}>
                    <button
                      className="home-routine-check"
                      type="button"
                      aria-label={`${completed ? "Completed" : "Complete"} ${data.title}`}
                      aria-pressed={completed}
                      onClick={() =>
                        item.kind === "routine" ? completeRoutine(item.data) : completeReminder(item.data)
                      }
                      disabled={completed}
                    >
                      <span className="home-routine-check-dot" aria-hidden="true">
                        {completed && <Check size={10} />}
                      </span>
                    </button>
                    <Link className="home-routine-copy" href={href}>
                      <strong>{data.title}</strong>
                      {completed ? (
                        <small>
                          {data.scope === "household" && data.home_completed_by_display_name
                            ? `Done by ${data.home_completed_by_display_name} · ${new Intl.DateTimeFormat("en-GB", { timeStyle: "short" }).format(new Date(data.home_completed_at!))}`
                            : `Done · ${new Intl.DateTimeFormat("en-GB", { timeStyle: "short" }).format(new Date(data.home_completed_at!))}`}
                        </small>
                      ) : (
                        <>
                          <small className="home-nudge-date">
                            {nudgeCardDateLabel(data.home_occurrence_date)}
                            {dueSuffix && ` · ${dueSuffix}`}
                          </small>
                          <small className="home-todo-kind">
                            {scopeLabel} · {kindLabel}
                          </small>
                        </>
                      )}
                    </Link>
                  </div>
                );
              })}
            </div>
            {todoItems.length > 3 && (
              <button
                className="home-routine-expand tertiary"
                type="button"
                aria-expanded={todoExpanded}
                aria-controls="home-routine-list"
                onClick={() => setTodoExpanded((expanded) => !expanded)}
              >
                {todoExpanded ? "Show less" : "Show more"}
              </button>
            )}
          </section>
        )}

        {activeHomeId && (
          <MealPlansTodayCard homeId={activeHomeId} members={members} desktopLayer={desktopLayer} released={mealsFeatureOn} />
        )}

        {calendarEnabled && (
          <section className="card home-section home-summary-card home-coming-up-card">
            <div className="section-heading">
              <img className="home-card-image" src="/images/home-coming-up.svg" alt="" aria-hidden="true" />
              <h2>Coming up</h2>
              <Link className="tertiary home-card-action" href="/calendar">
                See all
                <ChevronRight size={20} aria-hidden="true" />
              </Link>
            </div>
            {!upcoming.length ? (
              <p className="empty-mini">Nothing else planned yet.</p>
            ) : (
              <div className="home-event-list">
                {upcoming.map((event) => {
                  const stack = eventDateStack(event.start_at, event.timezone, event.is_all_day);
                  const timing = eventTiming(event);
                  return (
                    <EventRow
                      key={event.occurrence_id}
                      event={event}
                      members={membersForEvent(event.member_ids)}
                      leading={
                        <span className="home-event-date-stack">
                          <strong>
                            {stack.weekday} {stack.day}
                          </strong>
                          <small>{stack.month}</small>
                          <small className="home-event-time">{timing.leading}</small>
                        </span>
                      }
                      ending={timing.ending}
                    />
                  );
                })}
              </div>
            )}
          </section>
        )}

        {desktopLayer && listsFeatureOn && listsEnabled && <HomeHouseholdLists lists={householdLists} />}

        {!desktopShellActive && (
        <section className="card home-section home-summary-card home-around-house-card">
          <div className="section-heading">
            <img className="home-card-image" src="/images/home-around-house.svg" alt="" aria-hidden="true" />
            <h2>Around the house</h2>
          </div>
          <div className="quick-actions">
            <QuickActionsRow>
              {calendarEnabled && (
                <Link className="quick-action" href="/calendar">
                  <CalendarPlus size={20} aria-hidden="true" />
                  Add event
                </Link>
              )}
              {canInviteMore && (activeHome?.capabilities ?? []).includes("members.invite") && (
                <Link className="quick-action" href="/settings/members">
                  <UserPlus size={20} aria-hidden="true" />
                  Invite family
                </Link>
              )}
            </QuickActionsRow>
            <QuickActionsRow>
              {nudgesFeatureOn && (
                <Link
                  className={`quick-action${nudgesEntitled ? "" : " quick-action-locked"}`}
                  href="/settings/routines-reminders"
                >
                  {!nudgesEntitled && (
                    <span className="quick-action-lock" aria-hidden="true">
                      <Lock size={11} />
                    </span>
                  )}
                  <ClipboardList size={20} aria-hidden="true" />
                  Nudges
                </Link>
              )}
              {mealsFeatureOn && (
                <Link
                  className={`quick-action${mealsEnabled ? "" : " quick-action-locked"}`}
                  href="/meal-plans"
                >
                  {!mealsEnabled && (
                    <span className="quick-action-lock" aria-hidden="true">
                      <Lock size={11} />
                    </span>
                  )}
                  <UtensilsCrossed size={20} aria-hidden="true" />
                  Meal plans
                </Link>
              )}
              {listsFeatureOn && (
                <Link
                  className={`quick-action${listsEnabled ? "" : " quick-action-locked"}`}
                  href="/lists"
                >
                  {!listsEnabled && (
                    <span className="quick-action-lock" aria-hidden="true">
                      <Lock size={11} />
                    </span>
                  )}
                  <ListChecks size={20} aria-hidden="true" />
                  Lists
                </Link>
              )}
              {wishlistsFeatureOn && (
                <Link
                  className={`quick-action${wishlistsEnabled ? "" : " quick-action-locked"}`}
                  href="/wish-lists"
                >
                  {!wishlistsEnabled && (
                    <span className="quick-action-lock" aria-hidden="true">
                      <Lock size={11} />
                    </span>
                  )}
                  <Gift size={20} aria-hidden="true" />
                  Wishlists
                </Link>
              )}
            </QuickActionsRow>
            <QuickActionsRow>
              {drivewayEnabled && (
                <Link className="quick-action" href="/driveway">
                  <Car size={20} aria-hidden="true" />
                  Driveway
                </Link>
              )}
              {budgetEnabled && (
                <Link className="quick-action" href="/budget">
                  <WalletCards size={20} aria-hidden="true" />
                  Budget
                </Link>
              )}
            </QuickActionsRow>
          </div>
        </section>
        )}

        {showNotificationPrompt && (
          <section className="card notify-panel">
            <span className="notify-icon" aria-hidden="true">
              <Bell size={20} />
            </span>
            <div className="notify-copy">
              <strong>Stay in sync</strong>
              <p>Enable notifications so you never miss what matters.</p>
            </div>
            <button type="button" className="secondary" onClick={enableNotifications}>
              Enable
            </button>
          </section>
        )}

      </main>
    </AppShellContent>
  );
}
