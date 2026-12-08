"use client";

import { useSyncExternalStore } from "react";
import { dateKey, zonedToday } from "@/app/calendar/calendar-utils";
import { dayClockNow, serverDayClockNow, subscribeDayClock } from "../day-clock";

/** A theme's countdown target: a month and day in its season. */
export interface CountdownTarget {
  month: number;
  day: number;
}

/**
 * Whole days from `todayKey` (YYYY-MM-DD) to the target in the same month,
 * or null on or after the target day or outside that month. Seasonal themes
 * only ever count down within their season's month (Christmas: December).
 */
export function daysUntil(todayKey: string, target: CountdownTarget): number | null {
  const [, month, day] = todayKey.split("-").map(Number);
  if (month !== target.month || !day || day >= target.day) return null;
  return target.day - day;
}

function todayIn(timeZone: string, now: number): string | null {
  if (!now) return null;
  try {
    return dateKey(zonedToday(timeZone, new Date(now)));
  } catch {
    return null;
  }
}

const idle = () => () => undefined;

/**
 * Days until `target` today in `timeZone` (the household's), or null. Uses
 * the shared Home day clock (components/day-clock.ts), the same scheduler
 * as the Home date, so it adds no timer: it re-evaluates at local midnight,
 * at most a minute late, and on focus, visibility and native resume. With
 * no target (a theme without a countdown, or Classic) it subscribes to
 * nothing and does no work.
 */
export function useDaysUntil(target: CountdownTarget | undefined, timeZone: string): number | null {
  const key = useSyncExternalStore(
    target ? subscribeDayClock : idle,
    () => (target ? todayIn(timeZone, dayClockNow()) : null),
    () => (target ? todayIn(timeZone, serverDayClockNow()) : null),
  );
  return target && key ? daysUntil(key, target) : null;
}
