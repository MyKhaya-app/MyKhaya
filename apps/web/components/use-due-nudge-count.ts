"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { api } from "@mykhaya/api-client";
import { localIsoDate } from "@/app/home/routine-utils";

type HomeNudge = { home_occurrence_date?: string | null; home_completed_at?: string | null };

function tomorrowIso(today: string): string {
  const date = new Date(`${today}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

/** Open routines and reminders due today or tomorrow, overdue included:
 *  the same Home-occurrence data Home's Nudges card lists. */
export function dueNudgeCount(items: HomeNudge[], today: string = localIsoDate()): number {
  const tomorrow = tomorrowIso(today);
  return items.filter(
    (item) => !item.home_completed_at && Boolean(item.home_occurrence_date) && item.home_occurrence_date! <= tomorrow,
  ).length;
}

/**
 * The count beside Nudges in the desktop rail. Uses the requests Home already
 * makes (no new endpoint), only while `enabled` (the desktop layer is active
 * and the Home has Nudges), and refreshes when the Home or the page changes so
 * completing a nudge is reflected on the next navigation. Within one page the
 * count is kept: crossing 1280px back and forth (a window resize, an iPad Pro
 * rotation) reuses it instead of asking again. Null until known or
 * when it cannot be loaded: the rail then shows no count rather than a wrong one.
 */
export function useDueNudgeCount(homeId: string | null | undefined, enabled: boolean): number | null {
  const path = usePathname();
  const [count, setCount] = useState<number | null>(null);
  const known = useRef<{ key: string; count: number } | null>(null);

  useEffect(() => {
    if (!enabled || !homeId) {
      setCount(null);
      return;
    }
    const key = `${homeId}|${path}`;
    if (known.current?.key === key) {
      setCount(known.current.count);
      return;
    }
    let cancelled = false;
    Promise.all([api.routines(homeId, { home: true }), api.reminders(homeId, { home: true })])
      .then(([routines, reminders]) => {
        const due = dueNudgeCount([...routines.items, ...reminders.items]);
        known.current = { key, count: due };
        if (!cancelled) setCount(due);
      })
      .catch(() => {
        if (!cancelled) setCount(null);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, homeId, path]);

  return count;
}
