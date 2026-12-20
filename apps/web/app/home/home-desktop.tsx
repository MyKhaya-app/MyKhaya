"use client";

// Home's desktop layer (browser, 1280px and wider): the glance tiles, This
// week, Household lists and the Today card's "Now" line. Everything here
// renders only while useWideDesktopShellActive() is true, and the two
// requests it adds (the week's events, the Home's household lists) are made
// only then, once per Home: crossing 1280px again reuses them. Each section
// owns its loading, empty and error states, so one failing never affects
// another or the rest of Home.

import Link from "next/link";
import { useEffect, useState } from "react";
import { CalendarDays, ChevronRight, ClipboardList, ListChecks } from "lucide-react";
import type { EventOccurrence, HouseholdList, Member } from "@mykhaya/shared-types";
import { api } from "@mykhaya/api-client";
import { memberColour } from "@/components/avatar";
import { calendarDateAfter, dateKey, eventsForDay, weekRange, zonedTimeToUtc, zonedToday } from "../calendar/calendar-utils";
import { listIconImage } from "../lists/list-icons";

// Moved to components/ for Meal plans' Family favourites; re-exported here.
export { useOncePerHome, type Loadable } from "@/components/use-once-per-home";
import type { Loadable } from "@/components/use-once-per-home";

// --- This week -------------------------------------------------------------

export type WeekData = { days: string[]; events: EventOccurrence[] };

/** The current week in the Home's timezone, starting on the person's chosen
 *  first day (as Calendar does), with the Home's events in it. */
export async function loadWeek(homeId: string, timeZone: string, now: Date = new Date()): Promise<WeekData> {
  const weekStartsOn = await api
    .notificationPreferences()
    .then((preferences) => preferences.week_starts_on)
    .catch(() => "monday" as const);
  const { start } = weekRange(zonedToday(timeZone, now), weekStartsOn);
  const days = Array.from({ length: 7 }, (_, index) => calendarDateAfter(dateKey(start), index));
  const at = (key: string) => {
    const [year, month, day] = key.split("-").map(Number);
    return zonedTimeToUtc(year!, month!, day!, 0, 0, timeZone).toISOString();
  };
  const response = await api.listEvents(homeId, { start_at: at(days[0]!), end_at: at(calendarDateAfter(days[6]!, 1)) });
  return { days, events: response.items };
}

const WEEKDAY = (key: string, style: "short" | "long") =>
  new Intl.DateTimeFormat("en-GB", { weekday: style, timeZone: "UTC" }).format(new Date(`${key}T00:00:00Z`));
const DAY_NUMBER = (key: string) => String(Number(key.slice(8, 10)));
const LONG_DATE = (key: string) =>
  new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(`${key}T00:00:00Z`));

/** Where a This week day opens: Calendar's Week view on that day. */
export function weekDayHref(key: string): string {
  return `/calendar?view=week&date=${key}`;
}

export function HomeThisWeek({
  week,
  today,
  timeZone,
  members,
}: {
  week: Loadable<WeekData>;
  today: string;
  timeZone: string;
  members: Member[];
}) {
  const colourFor = (event: EventOccurrence) => {
    const member = members.find((candidate) => event.member_ids.includes(candidate.user_id));
    return member ? memberColour(member.user_id, member.colour) : "var(--colour-sage-dark)";
  };
  return (
    <section className="card home-section home-summary-card home-this-week" aria-labelledby="home-this-week-title">
      <div className="section-heading">
        <span className="home-card-icon" aria-hidden="true"><CalendarDays size={18} /></span>
        <h2 id="home-this-week-title">This week</h2>
        <Link className="tertiary home-card-action" href="/calendar?view=week">
          Open calendar
          <ChevronRight size={20} aria-hidden="true" />
        </Link>
      </div>
      {week.state === "error" ? (
        <p className="empty-mini">This week could not be loaded. Calendar has everything.</p>
      ) : week.state !== "ready" ? (
        <p className="empty-mini" aria-busy="true">Loading this week…</p>
      ) : (
        <ol className="home-week-strip">
          {week.value.days.map((key) => {
            const events = eventsForDay(week.value.events, key, timeZone);
            const label = `${LONG_DATE(key)}${key === today ? ", today" : ""}: ${events.length ? `${events.length} ${events.length === 1 ? "event" : "events"}` : "nothing planned"}`;
            return (
              <li key={key}>
                <Link className={`home-week-day${key === today ? " is-today" : ""}`} href={weekDayHref(key)} aria-label={label}>
                  <span className="home-week-day-head" aria-hidden="true">
                    <span>{WEEKDAY(key, "short")}</span>
                    <strong>{DAY_NUMBER(key)}</strong>
                  </span>
                  {events.slice(0, 4).map((event) => (
                    <span key={event.occurrence_id} className="home-week-event" style={{ background: colourFor(event) }} aria-hidden="true">
                      {event.title}
                    </span>
                  ))}
                  {events.length > 4 && <span className="home-week-more" aria-hidden="true">+{events.length - 4} more</span>}
                  {events.length === 0 && <span className="home-week-more" aria-hidden="true">Nothing planned</span>}
                </Link>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

// --- Household lists -------------------------------------------------------

export function loadHouseholdLists(homeId: string): Promise<HouseholdList[]> {
  return api.lists(homeId, { scope: "household" }).then((response) => response.items);
}

/** Unticked items across the Home's household lists: the glance tile. */
export function householdItemsToGet(lists: HouseholdList[]): number {
  return lists.reduce((total, list) => total + list.remaining_count, 0);
}

export function HomeHouseholdLists({ lists }: { lists: Loadable<HouseholdList[]> }) {
  return (
    <section className="card home-section home-summary-card home-household-lists" aria-labelledby="home-household-lists-title">
      <div className="section-heading">
        <span className="home-card-icon" aria-hidden="true"><ListChecks size={18} /></span>
        <h2 id="home-household-lists-title">Household lists</h2>
        <Link className="tertiary home-card-action" href="/lists">
          Lists
          <ChevronRight size={20} aria-hidden="true" />
        </Link>
      </div>
      {lists.state === "error" ? (
        <p className="empty-mini">Your lists could not be loaded. They are all in Lists.</p>
      ) : lists.state !== "ready" ? (
        <p className="empty-mini" aria-busy="true">Loading your lists…</p>
      ) : lists.value.length === 0 ? (
        <p className="empty-mini">
          No household lists yet. <Link href="/lists">Start one</Link>
        </p>
      ) : (
        <ul className="home-list-rows">
          {lists.value.slice(0, 5).map((list) => (
            <li key={list.id}>
              <Link className="home-list-row" href={`/lists/${list.id}`}>
                <img src={listIconImage(list.icon)} alt="" aria-hidden="true" />
                <strong>{list.name}</strong>
                <small>{list.remaining_count ? `${list.remaining_count} to get` : "All done"}</small>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// --- Glance tiles ----------------------------------------------------------

export interface GlanceTile {
  id: "events" | "nudges" | "lists";
  value: number;
  label: string;
  href: string;
}

/** The hero's glance tiles. A tile whose module is not released or not in
 *  the plan, or whose data is not available, is left out (never a zero that
 *  might be wrong). */
export function glanceTiles({
  eventsToday,
  nudgesDue,
  itemsToGet,
}: {
  eventsToday: number | null;
  nudgesDue: number | null;
  itemsToGet: number | null;
}): GlanceTile[] {
  const tiles: (GlanceTile | false)[] = [
    eventsToday !== null && { id: "events", value: eventsToday, label: eventsToday === 1 ? "event today" : "events today", href: "/calendar" },
    nudgesDue !== null && { id: "nudges", value: nudgesDue, label: nudgesDue === 1 ? "nudge due" : "nudges due", href: "/settings/routines-reminders" },
    itemsToGet !== null && { id: "lists", value: itemsToGet, label: itemsToGet === 1 ? "item on household lists" : "items on household lists", href: "/lists" },
  ];
  return tiles.filter((tile): tile is GlanceTile => Boolean(tile));
}

export function HomeGlance({ tiles }: { tiles: GlanceTile[] }) {
  if (tiles.length === 0) return null;
  const icons = { events: CalendarDays, nudges: ClipboardList, lists: ListChecks };
  return (
    <ul className="home-hero-glance" aria-label="At a glance">
      {tiles.map(({ id, value, label, href }) => {
        const Icon = icons[id];
        return (
          <li key={id}>
            <Link className="home-glance-tile" href={href}>
              <Icon size={16} aria-hidden="true" />
              <strong>{value}</strong>
              <span>{label}</span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

// --- Today's "Now" line ----------------------------------------------------

/** The current time as the Home reads it (its own timezone, 24-hour). */
export function homeClock(timeZone: string, now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone }).format(now);
}

/**
 * Where the "Now" line goes among today's events: before the first timed
 * event that has not started yet, after all-day ones; the list's length when
 * every timed event has started.
 */
export function nowLineIndex(events: Pick<EventOccurrence, "is_all_day" | "start_at">[], now: Date = new Date()): number {
  const index = events.findIndex((event) => !event.is_all_day && new Date(event.start_at).getTime() > now.getTime());
  return index === -1 ? events.length : index;
}

/** Re-renders once a minute while `enabled`, so the Now line moves. */
export function useMinuteClock(enabled: boolean): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    if (!enabled) return;
    setNow(new Date());
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, [enabled]);
  return now;
}

export function NowLine({ timeZone, now }: { timeZone: string; now: Date }) {
  return (
    <p className="home-now-line">
      <span>Now {homeClock(timeZone, now)}</span>
    </p>
  );
}
