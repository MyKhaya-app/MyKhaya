"use client";

import { useSyncExternalStore } from "react";
import { dayClockNow, serverDayClockNow, subscribeDayClock } from "@/components/day-clock";

function heroDateLabel(now: number): string {
  // Avoid rendering the server's date/timezone during hydration. The space
  // preserves the existing subtitle line until the device date is available.
  if (!now) return " ";
  const parts = new Intl.DateTimeFormat("en-GB", {
    weekday: "long", day: "numeric", month: "long",
  }).formatToParts(new Date(now));
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value;
  // Explicit punctuation keeps the requested format identical across ICU versions.
  return `${part("weekday")}, ${part("day")} ${part("month")}`;
}

export function HomeHeroDate() {
  // The shared Home day clock (components/day-clock.ts): local midnight, a
  // bounded recheck, focus, visibility and native resume. The label is the
  // snapshot, so this re-renders only when the date text changes.
  return useSyncExternalStore(
    subscribeDayClock,
    () => heroDateLabel(dayClockNow()),
    () => heroDateLabel(serverDayClockNow()),
  );
}
