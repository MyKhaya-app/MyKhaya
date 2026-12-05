import { registerPlugin } from "@capacitor/core";
import { nativePlatform, nativePluginAvailable } from "./native-runtime";

/**
 * TS-side contract for the iOS-only `AppIcon` plugin
 * (apps/ios-shell/native/plugin/AppIconPlugin.swift; Seasonal Themes
 * Phase 6). The Home Screen icon is installation-level device state: iOS is
 * the authority on which icon is applied, and nothing here reads or writes
 * an account preference.
 *
 * - Only approved keys are ever sent; the native side has its own allowlist
 *   and refuses anything else.
 * - Unsupported anywhere else: the web, Android, and an older iOS build
 *   without the plugin all report "not available" and show no controls.
 * - Never called automatically: only a user action in the App Themes page
 *   changes the icon (no startup, foreground, logout, account, Home, expiry
 *   or PCC trigger).
 */

import { NATIVE_ICON_KEYS, type NativeIconKey } from "./native-icon-keys";

export { NATIVE_ICON_KEYS, type NativeIconKey };

export interface NativeIconState {
  /** The device can show alternate icons. */
  supported: boolean;
  /** What iOS reports is applied now ("unknown": an icon this build does not know). */
  current: NativeIconKey | "unknown";
}

export type NativeIconFailure =
  /** Not running in an iOS build that has the plugin. */
  | "unavailable"
  /** The device does not support alternate icons. */
  | "unsupported"
  /** Not an approved icon. */
  | "unknown_icon"
  /** Another change is still waiting for iOS. */
  | "busy"
  /** The app was not in the foreground. */
  | "not_active"
  /** iOS did not apply the change. */
  | "failed";

export type NativeIconResult =
  | { ok: true; state: NativeIconState; changed: boolean }
  | { ok: false; reason: NativeIconFailure };

interface AppIconPlugin {
  getState(): Promise<{ supported: boolean; current: string }>;
  setIcon(options: { icon: NativeIconKey }): Promise<{ supported: boolean; current: string; changed: boolean }>;
}

const AppIcon = registerPlugin<AppIconPlugin>("AppIcon");

const FAILURES: readonly NativeIconFailure[] = ["unsupported", "unknown_icon", "busy", "not_active", "failed"];

function isIconKey(value: unknown): value is NativeIconKey {
  return typeof value === "string" && (NATIVE_ICON_KEYS as readonly string[]).includes(value);
}

function parseState(raw: unknown): NativeIconState | null {
  if (!raw || typeof raw !== "object") return null;
  const { supported, current } = raw as { supported?: unknown; current?: unknown };
  if (typeof supported !== "boolean") return null;
  return { supported, current: isIconKey(current) ? current : "unknown" };
}

/** The native capability is present in this installed build (no bridge call). */
export function nativeAppIconAvailable(): boolean {
  return nativePlatform() === "ios" && nativePluginAvailable("AppIcon");
}

let reading: Promise<NativeIconState | null> | null = null;

/**
 * What iOS reports now, or null when there is no usable native capability
 * (or the read failed). Callers that ask at the same moment share one bridge
 * call; a later call always asks iOS again (nothing is cached).
 */
export function readNativeAppIcon(): Promise<NativeIconState | null> {
  if (!nativeAppIconAvailable()) return Promise.resolve(null);
  if (reading) return reading;
  const run = Promise.resolve()
    .then(() => AppIcon.getState())
    .then(parseState)
    .catch(() => null)
    .finally(() => {
      reading = null;
    });
  reading = run;
  return run;
}

/** A recognised seasonal icon (never "unknown", never Classic) is on the device. */
export function isSeasonalIcon(state: NativeIconState | null): boolean {
  return Boolean(state?.supported && state.current !== "classic" && state.current !== "unknown");
}

let pending: Promise<NativeIconResult> | null = null;

/**
 * Ask iOS to apply an approved icon. Resolves only after iOS has answered,
 * with the icon iOS then reports. One change at a time: a second call while
 * one is waiting is refused ("busy") rather than queued.
 */
export function applyNativeAppIcon(icon: NativeIconKey): Promise<NativeIconResult> {
  if (!isIconKey(icon)) return Promise.resolve({ ok: false, reason: "unknown_icon" });
  if (!nativeAppIconAvailable()) return Promise.resolve({ ok: false, reason: "unavailable" });
  if (pending) return Promise.resolve({ ok: false, reason: "busy" });
  const run = Promise.resolve()
    .then(() => AppIcon.setIcon({ icon }))
    .then((raw): NativeIconResult => {
      const state = parseState(raw);
      if (!state) return { ok: false, reason: "failed" };
      return { ok: true, state, changed: Boolean((raw as { changed?: unknown }).changed) };
    })
    .catch((error: unknown): NativeIconResult => {
      const code = (error as { code?: unknown } | null)?.code;
      const reason = FAILURES.find((failure) => failure === code);
      return { ok: false, reason: reason ?? "failed" };
    })
    .finally(() => {
      pending = null;
    });
  pending = run;
  return run;
}
