"use client";

// Calendar's Week and Day views in the browser desktop layer (1280px and
// wider): a time grid with an all-day row, overlapping events side by side
// and a "now" line on today. Below 1280px, and in the native app, Week and
// Day keep their released presentations (page.tsx).

import { useEffect, useMemo, useRef } from "react";
import { contrastText, resolveColour } from "@mykhaya/design-tokens";
import type { EventOccurrence } from "@mykhaya/shared-types";
import { dateKey, displayDate, eventDateBounds } from "./calendar-utils";

export const HOUR_HEIGHT = 48;
const FIRST_VISIBLE_HOUR = 7;

/** Minutes after local midnight of an instant, in `timeZone`. */
export function zonedMinutes(value: string | Date, timeZone: string): number {
  const parts = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone }).formatToParts(
    typeof value === "string" ? new Date(value) : value,
  );
  const hour = Number(parts.find((part) => part.type === "hour")?.value ?? 0);
  const minute = Number(parts.find((part) => part.type === "minute")?.value ?? 0);
  return hour * 60 + minute;
}

/** All-day events and events crossing midnight go in the all-day row. */
export function isAllDayRow(event: EventOccurrence, timeZone: string): boolean {
  if (event.is_all_day) return true;
  const { startKey, endKey } = eventDateBounds(event, timeZone);
  return startKey !== endKey;
}

export interface TimedBlock {
  event: EventOccurrence;
  start: number;
  end: number;
  lane: number;
  lanes: number;
}

/**
 * One day's timed events placed side by side: events that overlap (directly
 * or through a chain) form a cluster, each takes the lowest free lane, and
 * every event in a cluster shares its width equally.
 */
export function layoutDay(events: EventOccurrence[], timeZone: string): TimedBlock[] {
  const blocks = events
    .map((event) => {
      const start = zonedMinutes(event.start_at, timeZone);
      const end = Math.max(start + 15, zonedMinutes(event.end_at, timeZone) || 24 * 60);
      return { event, start, end, lane: 0, lanes: 1 };
    })
    .sort((a, b) => a.start - b.start || b.end - a.end || a.event.title.localeCompare(b.event.title));
  let cluster: TimedBlock[] = [];
  let clusterEnd = -1;
  let laneEnds: number[] = [];
  const close = () => {
    for (const block of cluster) block.lanes = laneEnds.length;
    cluster = [];
    laneEnds = [];
  };
  for (const block of blocks) {
    if (block.start >= clusterEnd) close();
    const free = laneEnds.findIndex((end) => end <= block.start);
    block.lane = free === -1 ? laneEnds.length : free;
    laneEnds[block.lane] = block.end;
    cluster.push(block);
    clusterEnd = Math.max(clusterEnd, block.end);
  }
  close();
  return blocks;
}

export interface AllDayBar {
  event: EventOccurrence;
  first: number;
  last: number;
  row: number;
}

/** The all-day row: each event one bar from its first to its last day in
 *  view, stacked into the lowest row where it fits. */
export function layoutAllDay(events: EventOccurrence[], days: string[], timeZone: string): AllDayBar[] {
  const rows: number[][] = [];
  return events
    .map((event) => {
      const { startKey, endKey } = eventDateBounds(event, timeZone);
      // Clipped to the days in view: the first day on or after its start,
      // the last day on or before its end.
      const first = days.findIndex((day) => day >= startKey);
      const last = days.reduce((found, day, index) => (day <= endKey ? index : found), -1);
      return { event, first, last };
    })
    .filter((bar) => bar.first !== -1 && bar.last >= bar.first)
    .sort((a, b) => a.first - b.first || b.last - b.first - (a.last - a.first))
    .map((bar) => {
      let row = rows.findIndex((taken) => taken.every((index) => index < bar.first || index > bar.last));
      if (row === -1) row = rows.push([]) - 1;
      for (let index = bar.first; index <= bar.last; index += 1) rows[row]!.push(index);
      return { ...bar, row };
    });
}

const timeLabel = (minutes: number) => `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const colourOf = (event: EventOccurrence) => resolveColour(event.label?.color ?? event.calendar_color);

export function TimeGrid({
  days,
  events,
  timeZone,
  today,
  now,
  onSelect,
  onDay,
  selectedKey,
}: {
  days: Date[];
  events: EventOccurrence[];
  timeZone: string;
  today: string;
  now: Date;
  onSelect: (event: EventOccurrence) => void;
  onDay: (day: Date) => void;
  selectedKey: string;
}) {
  const keys = days.map((day) => dateKey(day));
  // The days as one string, so the layouts recompute when the days change
  // rather than whenever a new array of the same days is passed.
  const dayKeys = keys.join(",");
  const allDay = useMemo(() => events.filter((event) => isAllDayRow(event, timeZone)), [events, timeZone]);
  const bars = useMemo(() => layoutAllDay(allDay, dayKeys.split(","), timeZone), [allDay, dayKeys, timeZone]);
  const perDay = useMemo(
    () =>
      dayKeys.split(",").map((key) =>
        layoutDay(
          events.filter((event) => !isAllDayRow(event, timeZone) && eventDateBounds(event, timeZone).startKey === key),
          timeZone,
        ),
      ),
    [events, dayKeys, timeZone],
  );
  const scroller = useRef<HTMLDivElement>(null);
  const earliest = Math.min(...perDay.flat().map((block) => block.start), FIRST_VISIBLE_HOUR * 60);

  // Opens at the first event or 7:00, whichever is earlier, once per view.
  useEffect(() => {
    if (scroller.current) scroller.current.scrollTop = Math.max(0, Math.floor(earliest / 60) * HOUR_HEIGHT - 8);
    // Only when the days change: not on every new event list or minute.
  }, [dayKeys]);

  const nowMinutes = zonedMinutes(now, timeZone);
  const columns = { "--time-grid-days": days.length } as React.CSSProperties;
  return (
    <div className="time-grid" style={columns}>
      <div className="time-grid-head" role="row">
        <span aria-hidden="true" />
        {days.map((day, index) => (
          <button
            key={keys[index]}
            type="button"
            className={`time-grid-day${keys[index] === today ? " is-today" : ""}${keys[index] === selectedKey ? " is-selected" : ""}`}
            onClick={() => onDay(day)}
            aria-label={`${displayDate(day, { weekday: "long", day: "numeric", month: "long" }, "UTC")}${keys[index] === today ? ", today" : ""}`}
          >
            <span>{displayDate(day, { weekday: "short" }, "UTC")}</span>
            <strong>{day.getUTCDate()}</strong>
          </button>
        ))}
      </div>
      <div className="time-grid-all-day" style={{ "--all-day-rows": Math.max(1, ...bars.map((bar) => bar.row + 1)) } as React.CSSProperties}>
        <span className="time-grid-all-day-label">All day</span>
        {bars.map(({ event, first, last, row }) => {
          const colour = colourOf(event);
          return (
            <button
              key={event.occurrence_id}
              type="button"
              className="time-grid-all-day-event"
              style={{ gridColumn: `${first + 2} / ${last + 3}`, gridRow: row + 1, background: colour, color: contrastText(colour) }}
              onClick={() => onSelect(event)}
            >
              {event.title}
            </button>
          );
        })}
      </div>
      <div className="time-grid-scroll" ref={scroller}>
        <div className="time-grid-body" style={{ height: 24 * HOUR_HEIGHT }}>
          <div className="time-grid-hours" aria-hidden="true">
            {Array.from({ length: 24 }, (_, hour) => (
              <span key={hour} style={{ top: hour * HOUR_HEIGHT }}>{hour ? timeLabel(hour * 60) : ""}</span>
            ))}
          </div>
          {perDay.map((blocks, index) => (
            <div key={keys[index]} className={`time-grid-column${keys[index] === today ? " is-today" : ""}`}>
              {blocks.map(({ event, start, end, lane, lanes }) => {
                const colour = colourOf(event);
                return (
                  <button
                    key={event.occurrence_id}
                    type="button"
                    className="time-grid-event"
                    style={{
                      top: (start / 60) * HOUR_HEIGHT,
                      height: Math.max(22, ((end - start) / 60) * HOUR_HEIGHT - 2),
                      left: `calc(${(lane / lanes) * 100}% + 2px)`,
                      width: `calc(${100 / lanes}% - 4px)`,
                      background: colour,
                      color: contrastText(colour),
                    }}
                    onClick={() => onSelect(event)}
                    aria-label={`${event.title}, ${timeLabel(start)} to ${timeLabel(end % (24 * 60))}`}
                  >
                    <strong>{event.title}</strong>
                    <small>{timeLabel(start)}–{timeLabel(end % (24 * 60))}</small>
                  </button>
                );
              })}
              {keys[index] === today && (
                <span className="time-grid-now" style={{ top: (nowMinutes / 60) * HOUR_HEIGHT }} aria-label={`Now, ${timeLabel(nowMinutes)}`} role="img" />
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
