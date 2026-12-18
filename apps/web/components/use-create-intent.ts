"use client";

import { useEffect, useRef } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

/** What `?create=` may ask a module page to start: the header Add menu's
 *  items. Any other value is ignored. */
export const CREATE_INTENTS = ["event", "reminder", "routine", "todo", "meal"] as const;
export type CreateIntent = (typeof CREATE_INTENTS)[number];

export function parseCreateIntent(value: string | null | undefined): CreateIntent | null {
  return (CREATE_INTENTS as readonly string[]).includes(value ?? "") ? (value as CreateIntent) : null;
}

export type CreateSlot = "breakfast" | "lunch" | "dinner";
export interface CreateDetails {
  /** `?slot=` with `create=meal`: breakfast, lunch or dinner. */
  slot: CreateSlot | null;
  /** `?date=` with `create=meal`: a real calendar date, YYYY-MM-DD. */
  date: string | null;
}

/** A meal intent's optional slot and date, each kept only if valid. */
export function parseCreateDetails(params: URLSearchParams): CreateDetails {
  const slot = params.get("slot");
  const date = params.get("date");
  let validDate: string | null = null;
  if (date && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
    const parsed = new Date(`${date}T00:00:00.000Z`);
    if (!Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === date) validDate = date;
  }
  return {
    slot: slot === "breakfast" || slot === "lunch" || slot === "dinner" ? slot : null,
    date: validDate,
  };
}

/** The current URL without its `create` parameter (and, for a meal, the
 *  `slot` and `date` that belong to it), keeping every other one. */
export function withoutCreateParam(pathname: string, search: string, intent: CreateIntent | null = null): string {
  const params = new URLSearchParams(search);
  params.delete("create");
  if (intent === "meal") {
    params.delete("slot");
    params.delete("date");
  }
  const rest = params.toString();
  return rest ? `${pathname}?${rest}` : pathname;
}

/**
 * Opens a page's own create sheet when it is reached with `?create=<intent>`
 * (the desktop header's Add menu links this way). `onIntent` runs once, only
 * when `ready` (the page has loaded and would show its own Add control for
 * that intent), and the parameter is then removed with `router.replace`, so no
 * extra history entry is made and Back or a reload does not open it again.
 * Values the page does not accept, or that are not create intents at all, are
 * ignored and left alone. Works the same on every presentation: it only does
 * what the page's own Add button does.
 */
export function useCreateIntent(
  accepts: readonly CreateIntent[],
  ready: boolean,
  onIntent: (intent: CreateIntent, details: CreateDetails) => void,
) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const intent = parseCreateIntent(searchParams?.get("create"));
  const handled = useRef<string | null>(null);
  const latest = useRef(onIntent);
  latest.current = onIntent;

  useEffect(() => {
    if (!ready || !intent || !accepts.includes(intent)) return;
    const key = `${pathname}?${searchParams?.toString() ?? ""}`;
    if (handled.current === key) return;
    handled.current = key;
    const search = searchParams?.toString() ?? "";
    latest.current(intent, parseCreateDetails(new URLSearchParams(search)));
    router.replace(withoutCreateParam(pathname, search, intent), { scroll: false });
  }, [accepts, intent, pathname, ready, router, searchParams]);
}
