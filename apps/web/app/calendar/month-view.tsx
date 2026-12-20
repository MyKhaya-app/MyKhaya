"use client";

import { Fragment, useMemo } from "react";
import { Plus, Users } from "lucide-react";
import type { CalendarHighlight, EventOccurrence } from "@mykhaya/shared-types";
import { contrastText, resolveColour } from "@mykhaya/design-tokens";
import { useThemePresentation } from "@/components/themes/app-theme";
import { usePrefersReducedMotion, useMonthSwipe } from "./use-month-swipe";
import {
  addMonths,
  dateKey,
  displayDate,
  eventDateBounds,
  eventTime,
  layoutWeekEvents,
  monthCells,
  resolveMultiDaySegmentDay,
  zonedDateKey,
} from "./calendar-utils";

// Wraps MonthView with swipe-to-navigate: a horizontal drag "peeks" at the
// adjacent month (a plain MonthView rendered with that month's own cells,
// same component, no separate rendering path) and, past the gesture
// threshold, hands off to the exact same `onNavigate` the Previous/Next
// buttons already use — see move() in calendar/page.tsx. No swipe-specific
// month/focus state exists anywhere; useMonthSwipe only ever drives a CSS
// transform on the track, never React state, so a drag can't get out of
// sync with the real focusDate.
export function MonthSwipeView({
  cells,
  events,
  focusDate,
  timeZone,
  weekStartsOn,
  onDay,
  onNavigate,
  highlights,
  selectedKey,
  visibleRowCap,
  onAddDay,
}: {
  cells: Date[];
  events: EventOccurrence[];
  focusDate: Date;
  timeZone: string;
  weekStartsOn?: "monday" | "sunday";
  onDay: (day: Date) => void;
  onNavigate: (direction: -1 | 1) => void;
  highlights?: CalendarHighlight[];
  /** Date key of the day shown beside the grid (expanded layout), if any. */
  selectedKey?: string;
  visibleRowCap?: number;
  /** Browser desktop layer only: each day's own Add (see MonthView). */
  onAddDay?: (day: Date) => void;
}) {
  const reducedMotion = usePrefersReducedMotion();
  const { trackRef, containerHandlers } = useMonthSwipe({
    onSwipeLeft: () => onNavigate(1),
    onSwipeRight: () => onNavigate(-1),
    reducedMotion,
  });
  // Adjacent months' events aren't separately fetched (the existing month
  // fetch already pads its range to cover the leading/trailing days visible
  // in this month's own grid — see fetchRange in calendar/page.tsx) —
  // passing the same `events` list here costs nothing extra and correctly
  // shows whatever overlap already loaded, rather than firing new API calls.
  const previousDate = useMemo(() => addMonths(focusDate, -1), [focusDate]);
  const nextDate = useMemo(() => addMonths(focusDate, 1), [focusDate]);
  const previousCells = useMemo(() => monthCells(previousDate, weekStartsOn), [previousDate, weekStartsOn]);
  const nextCells = useMemo(() => monthCells(nextDate, weekStartsOn), [nextDate, weekStartsOn]);

  return (
    <div className="calendar-month-swipe" {...containerHandlers}>
      <div className="calendar-month-swipe-track" ref={trackRef}>
        <div className="calendar-month-swipe-panel" aria-hidden="true">
          <MonthView
            cells={previousCells}
            events={events}
            focusDate={previousDate}
            timeZone={timeZone}
            weekStartsOn={weekStartsOn}
            onDay={onDay}
            highlights={highlights}
            visibleRowCap={visibleRowCap}
          />
        </div>
        <div className="calendar-month-swipe-panel">
          <MonthView
            cells={cells}
            events={events}
            focusDate={focusDate}
            timeZone={timeZone}
            weekStartsOn={weekStartsOn}
            onDay={onDay}
            highlights={highlights}
            selectedKey={selectedKey}
            visibleRowCap={visibleRowCap}
            onAddDay={onAddDay}
          />
        </div>
        <div className="calendar-month-swipe-panel" aria-hidden="true">
          <MonthView
            cells={nextCells}
            events={events}
            focusDate={nextDate}
            timeZone={timeZone}
            weekStartsOn={weekStartsOn}
            onDay={onDay}
            highlights={highlights}
            visibleRowCap={visibleRowCap}
          />
        </div>
      </div>
    </div>
  );
}

// Show at most this many event bars per week before collapsing the rest into a
// "+N more" indicator — a week with nothing more than this stays compact instead of
// reserving space for events it doesn't have. Raised from 3 to 5 so the denser
// mobile chip styling (see .calendar-week .month-event) can actually surface more
// of a busy day's events before collapsing, matching a traditional compact family
// calendar rather than needing to open the day sheet for every third event.
const MONTH_VISIBLE_ROW_CAP = 5;
// The expanded native layout's shorter rows fit three lanes (mockup page 4);
// the rest of a busy day still shows as "+N more" and in the day panel.
export const EXPANDED_MONTH_VISIBLE_ROW_CAP = 3;

export function MonthView({
  cells,
  events,
  focusDate,
  timeZone,
  weekStartsOn,
  onDay,
  highlights,
  selectedKey,
  visibleRowCap = MONTH_VISIBLE_ROW_CAP,
  onAddDay,
}: {
  cells: Date[];
  events: EventOccurrence[];
  focusDate: Date;
  timeZone: string;
  weekStartsOn?: "monday" | "sunday";
  onDay: (day: Date) => void;
  highlights?: CalendarHighlight[];
  selectedKey?: string;
  visibleRowCap?: number;
  /**
   * Browser desktop layer only: a "+" for each day that opens Add event on
   * it, shown while the day is hovered or has keyboard focus. Choosing the
   * day itself selects it (it does not add), so the "+" is its own stop in
   * the tab order, straight after its day. Without it, the cells are as
   * released.
   */
  onAddDay?: (day: Date) => void;
}) {
  highlights = highlights ?? [];
  const weekdayLabels = weekStartsOn === "sunday"
    ? ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    : ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const todayKey = zonedDateKey(new Date(), timeZone);
  // A theme's optional holiday treatment (registry.tsx); Classic has none.
  const { holidayCell } = useThemePresentation();
  const bounds = useMemo(
    () => new Map(events.map((event) => [event.occurrence_id, eventDateBounds(event, timeZone)])),
    [events, timeZone],
  );
  // monthCells always pads to a fixed 6-week/42-cell grid, but not every
  // month actually needs all 6 — when the last row is entirely spillover
  // from next month, it's dropped so that row's reserved vertical space
  // goes to the weeks that actually belong to this month instead (see
  // --calendar-week-count, read by the mobile per-row height clamp() in
  // styles.css, so a 5-week month gets taller rows than a 6-week one).
  const weekCount = useMemo(() => {
    const lastWeek = cells.slice(35, 42);
    const lastWeekBelongsToThisMonth = lastWeek.some(
      (day) => day.getUTCMonth() === focusDate.getUTCMonth(),
    );
    return lastWeekBelongsToThisMonth ? 6 : 5;
  }, [cells, focusDate]);
  return (
    <section className="calendar-month" aria-label="Month view">
      <div className="calendar-weekdays" aria-hidden="true">
        {weekdayLabels.map((label) => <span key={label}>{label}</span>)}
      </div>
      <div
        className="calendar-weeks"
        style={{ "--calendar-week-count": weekCount } as React.CSSProperties}
      >
        {Array.from({ length: weekCount }, (_, weekIndex) => {
          const days = cells.slice(weekIndex * 7, weekIndex * 7 + 7);
          const weekStart = dateKey(days[0]!);
          // Multi-day events get lane priority over single-day ones — see
          // layoutWeekEvents's own doc comment (calendar-utils.ts) for the
          // packing rule; this call is the only place that priority is
          // decided, so every downstream computation below (hidden counts,
          // visible-row cap) just consumes whatever lanes it returned.
          const rows = layoutWeekEvents(events, days, bounds);
          const rowCount = rows.reduce((max, item) => Math.max(max, item.row + 1), 0);
          const hiddenByDay = days.map((day) => rows.filter((item) => item.row >= visibleRowCap && item.start <= days.indexOf(day) && item.end >= days.indexOf(day)).length);
          // The whole point: a week with 0-1 events only reserves 0-1 event-row
          // tracks, not a fixed 4-row block every week gets regardless of content.
          const visibleRowCount = Math.min(rowCount, visibleRowCap);
          return (
            <div
              className="calendar-week"
              key={weekStart}
              // A week with a "+N more" chip gets one more track for it, so
              // the chip (pinned to the bottom of the day) never covers the
              // last visible event where rows are short.
              style={{
                gridTemplateRows: `var(--month-day-number-h) repeat(${visibleRowCount}, var(--month-event-row-h))${
                  hiddenByDay.some((count) => count > 0) ? " var(--month-overflow-row-h, 0px)" : ""
                }`,
              }}
            >
              {days.map((day, index) => {
                const key = dateKey(day);
                const dayHighlights = highlights.filter((item) => item.date === key);
                const birthdays = dayHighlights.filter((item) => item.kind === "birthday");
                const holidays = dayHighlights.filter((item) => item.kind === "holiday");
                const christmas = holidays.some((item) => item.label.toLowerCase().includes("christmas"));
                // A theme's holiday treatment applies only to the household's
                // own matching holiday on its date (e.g. Christmas Day).
                const themedHoliday = holidayCell && key.endsWith(`-${holidayCell.monthDay}`)
                  ? holidays.find((item) => holidayCell.matches(item.label))
                  : undefined;
                const themedDay = Boolean(themedHoliday);
                const decoration = themedDay && holidayCell ? <holidayCell.Decoration /> : christmas ? "🎅" : birthdays.length > 0 ? "🎂" : holidays.length > 0 ? holidays[0]?.flag_emoji : null;
                const count = events.filter((event) => {
                  const { startKey, endKey } = bounds.get(event.occurrence_id)!;
                  return startKey <= key && endKey >= key;
                }).length;
                const hidden = hiddenByDay[index] ?? 0;
                // The whole cell — blank space, the date number, the overflow
                // chip — is one hit target that opens this date's Day List
                // (Month View → Day List → Event Detail; see month-event's
                // own onClick below for why event bars are a *separate*
                // element rather than nested inside this one). day-number/
                // overflow-events are decorative spans, not nested buttons —
                // their info is already in this article's own aria-label —
                // so there is exactly one interactive element per day cell
                // and no risk of a bubbled click firing onDay twice.
                const dayLabel = displayDate(day, { weekday: "long", day: "numeric", month: "long", year: "numeric" }, "UTC");
                return (
                  <Fragment key={key}>
                  <article
                    className={`calendar-day${dayHighlights.length ? " has-calendar-highlight" : ""}${themedDay ? " theme-holiday-day" : ""}${key === todayKey ? " today" : ""}${key === selectedKey ? " selected" : ""}${day.getUTCMonth() !== focusDate.getUTCMonth() ? " outside" : ""}${(weekStartsOn === "sunday" ? index === 0 : index === 6) ? " sunday" : ""}`}
                    style={{ gridColumn: index + 1, gridRow: "1 / -1" }}
                    role="button"
                    tabIndex={0}
                    onClick={() => onDay(day)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        onDay(day);
                      }
                    }}
                    aria-label={`${dayLabel}${key === selectedKey ? ", selected" : ""}, ${count} events${dayHighlights.length ? `, ${dayHighlights.map((item) => item.label).join(", ")}` : ""}`}
                  >
                    <span className="day-number" aria-hidden="true">
                      {decoration && <span className="calendar-highlight-decoration">{decoration}</span>}
                      <span>{day.getUTCDate()}</span>
                    </span>
                    {dayHighlights.length > 0 && <span className="calendar-highlight-labels">
                      {holidays.slice(0, 2).map((item) =>
                        holidayCell && item === themedHoliday ? (
                          // Short on phones, full on wider layouts (CSS).
                          <span key={`${item.source_id}-${item.label}`} className="theme-holiday-label" title={item.label}>
                            <span className="theme-holiday-label-short">{holidayCell.shortLabel}</span>
                            <span className="theme-holiday-label-full">{holidayCell.fullLabel}</span>
                          </span>
                        ) : (
                          <span key={`${item.source_id}-${item.label}`} title={item.label}>{item.label}</span>
                        ),
                      )}
                      {birthdays.length > 0 && <span title={birthdays.map((item) => item.label).join(", ")}>{birthdays.length === 1 ? birthdays[0]?.label : `${birthdays.length} birthdays`}</span>}
                    </span>}
                    {hidden > 0 && (
                      <span className="overflow-events" aria-hidden="true">
                        +{hidden} more
                      </span>
                    )}
                  </article>
                  {onAddDay && (
                    // A sibling of its day, never inside it: the day is
                    // itself a button. Shown by CSS on hover or focus of
                    // either (the "Desktop web" section of app/styles.css).
                    <button
                      type="button"
                      className="calendar-day-add icon-button secondary"
                      style={{ gridColumn: index + 1, gridRow: "1" }}
                      onClick={() => onAddDay(day)}
                      aria-label={`Add event on ${dayLabel}`}
                    >
                      <Plus size={14} aria-hidden="true" />
                    </button>
                  )}
                  </Fragment>
                );
              })}
              {rows.filter((item) => item.row < visibleRowCap).map(({ event, start, end, row }) => {
                // A multi-day event keeps its "spanning bar" treatment (see
                // .month-event-span) on every week segment it touches, even a segment
                // that only covers one day of that week (e.g. an event ending on a
                // week's first day) — styling must key off the event's own duration,
                // not how much of it happens to fall in this particular week, or a
                // continuation segment would silently look like a different event.
                const { startKey, endKey } = bounds.get(event.occurrence_id)!;
                const isMultiDay = endKey !== startKey;
                const segmentDays = end - start + 1;
                const isContinuation = startKey < weekStart;
                // A segment too narrow for its title to read as anything but a
                // meaningless fragment ("Te…", "0…") shows no text at all — a blank
                // coloured bar still communicates "this event continues here," which a
                // squeezed fragment does not.
                const showTitle = !isMultiDay || segmentDays >= 2;
                // Solid Calendar Tag colour for every event — single-day, all-day and
                // multi-day alike (see .calendar-week .month-event) — with the text
                // colour picked for contrast against that specific colour, the same
                // contrastText/resolveColour pairing Avatar already uses for initials
                // on a member's colour.
                const eventColour = resolveColour(event.label?.color ?? event.calendar_color);
                const eventTextColour = contrastText(eventColour);
                return (
                  <button
                    key={`${event.occurrence_id}-${weekStart}`}
                    type="button"
                    className={`month-event${isMultiDay ? " month-event-span" : ""}`}
                    style={
                      {
                        "--event-color": eventColour,
                        "--event-text-color": eventTextColour,
                        gridColumn: `${start + 1} / ${end + 2}`,
                        gridRow: row + 2,
                      } as React.CSSProperties
                    }
                    // Month View → Day List → Event Detail: an event
                    // representation in Month view never opens the event
                    // directly — it opens the Day List for whichever date
                    // was actually tapped. For a single-day chip that's
                    // simply this segment's one day; for a multi-day bar
                    // (still one continuous visual element, no internal
                    // seams) the tapped x position picks which day column
                    // within the span was meant — see
                    // resolveMultiDaySegmentDay's own doc comment.
                    onClick={(clickEvent) =>
                      onDay(
                        resolveMultiDaySegmentDay(
                          days,
                          start,
                          end,
                          clickEvent.clientX,
                          clickEvent.currentTarget.getBoundingClientRect(),
                        ),
                      )
                    }
                    aria-label={`${eventTime(event, timeZone)} ${event.title}${
                      event.shared_by_home_name ? `, shared by ${event.shared_by_home_name}` : ""
                    }`}
                    title={
                      event.shared_by_home_name
                        ? `${event.title} · Shared by ${event.shared_by_home_name}`
                        : event.title
                    }
                  >
                    {showTitle ? (
                      <>
                        {isContinuation ? "↳ " : ""}
                        {event.shared_by_home_name && (
                          <Users
                            className="month-event-shared-icon"
                            size={10}
                            aria-hidden="true"
                          />
                        )}
                        {/* Its own box so a long title ellipsises: the
                            chip is a flex container, and text-overflow
                            never applies to a flex container's bare text. */}
                        <span className="month-event-title">{event.title}</span>
                      </>
                    ) : (
                      ""
                    )}
                  </button>
                );
              })}
            </div>
          );
        })}
      </div>
    </section>
  );
}
