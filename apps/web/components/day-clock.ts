"use client";

import { App } from "@capacitor/app";
import { isNativeShell } from "./native-runtime";

/**
 * One shared "which day is it" clock for the Home screen, extracted
 * unchanged from HomeHeroDate so every subscriber (the hero date, and a
 * seasonal countdown when a theme draws one) shares a single scheduler
 * instead of each running its own.
 *
 * It rechecks the time at the device's local midnight, at most a minute
 * apart (so device clock or timezone changes are caught while Home stays
 * open), and when the app is focused, becomes visible or resumes natively.
 * Nothing runs while nobody subscribes; the last unsubscribe removes the
 * timer and listeners. Subscribers read `now` and derive their own value
 * from it, so they only re-render when that value actually changes.
 */

type Listener = () => void;

const listeners = new Set<Listener>();
let now = 0;
let timer: number | undefined;
let stop: (() => void) | undefined;

function schedule() {
  window.clearTimeout(timer);
  const midnight = new Date(now);
  midnight.setHours(24, 0, 0, 0);
  // Local midnight respects DST. A bounded recheck also catches device
  // clock/timezone changes while Home stays open.
  timer = window.setTimeout(refresh, Math.min(midnight.getTime() - now, 60_000));
}

function refresh() {
  if (!listeners.size) return;
  now = Date.now();
  schedule();
  for (const listener of [...listeners]) listener();
}

function start() {
  const onVisibility = () => {
    if (document.visibilityState === "visible") refresh();
  };
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("focus", refresh);
  const nativeListener = isNativeShell()
    ? App.addListener("appStateChange", ({ isActive }) => {
        if (isActive) refresh();
      })
    : undefined;
  stop = () => {
    window.clearTimeout(timer);
    timer = undefined;
    document.removeEventListener("visibilitychange", onVisibility);
    window.removeEventListener("focus", refresh);
    void nativeListener?.then((handle) => handle.remove()).catch(() => undefined);
    now = 0;
  };
}

/** useSyncExternalStore subscribe. */
export function subscribeDayClock(listener: Listener): () => void {
  listeners.add(listener);
  if (listeners.size === 1) start();
  refresh();
  return () => {
    listeners.delete(listener);
    if (!listeners.size) {
      stop?.();
      stop = undefined;
    }
  };
}

/** The time of the last check (0 before anything subscribes, and on the
 * server, so nothing date-dependent renders during hydration). */
export function dayClockNow(): number {
  return now;
}

export function serverDayClockNow(): number {
  return 0;
}
