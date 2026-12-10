"use client";

import { createContext, createElement, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { App } from "@capacitor/app";
import type {
  Appearance,
  AppearanceActivation,
  AppearanceThemeOption,
  AppearanceUpdate,
  AppearanceWelcome,
  SeasonalThemesSource,
  ThemeKey,
} from "@mykhaya/shared-types";
import { ApiError, api } from "@mykhaya/api-client";
import { useAuth } from "../auth-provider";
import { featureEnabled, useHomeAccess } from "../home-access";
import { isNativeShell } from "../native-runtime";
import { useActiveHome } from "../use-active-home";
import {
  MIN_REFRESH_MS,
  PREFETCH_LEAD_MS,
  RESUME_MIN_INTERVAL_MS,
  classifyFailure,
  parseAppearance,
  retryDelayMs,
  validityMs,
} from "./appearance-state";
import { isClientSupported, presentationFor, supportedTheme, type ThemePresentation } from "./registry";

/**
 * Personal app theme for the authenticated consumer shell.
 *
 * Mounted only by PersistentAppShell (never PCC, marketing, public, auth,
 * legal or excluded routes). It never blocks rendering: Classic is shown
 * whenever the session, the active Home's eligibility or the answer itself is
 * unresolved, failed, expired or belongs to another session or Home.
 *
 * Resolution is keyed by (signed-in user, active Home). A response is applied
 * only if its key is still current, so a reply that arrives after a sign-out,
 * account switch or Home switch is discarded. See
 * docs/architecture/app-themes.md ("Frontend").
 */

export type AppThemeStatus =
  /** No authenticated session or no active Home yet (or no provider): Classic. */
  | "inactive"
  /** Resolving for the current session and Home: Classic meanwhile. */
  | "loading"
  /** A current, valid answer for this session and Home. */
  | "ready"
  /** The answer's validity has run out; re-resolving. Classic meanwhile. */
  | "expired"
  /** App Themes is switched off (404): expected, Classic, not an error. */
  | "unavailable"
  /** Could not resolve (offline, server or session problem): Classic. */
  | "error";

export interface AppThemeState {
  status: AppThemeStatus;
  /** The active Home the eligibility below belongs to. */
  homeId: string | null;
  /** The effective seasonal themes switch, as the server resolved it (the
   * person's own setting, the platform default, or PCC's one-time
   * enablement). Never stored by reading it. */
  seasonalThemesEnabled: boolean;
  /** Why seasonalThemesEnabled has its value. */
  seasonalThemesSource: SeasonalThemesSource;
  /** Personal choice that is still valid this season, if any. */
  selectedTheme: ThemeKey | null;
  /** Family/Ultimate entitlement in the active Home (server-resolved). */
  entitled: boolean;
  /** Seasonal availability (and lock state) as the server reports it. */
  themes: AppearanceThemeOption[];
  /** What the server says should show, before client asset compatibility. */
  serverEffectiveTheme: ThemeKey | null;
  /** Whether this build can draw serverEffectiveTheme. */
  clientSupported: boolean;
  /** What the shell actually renders. Always a theme this build can draw. */
  effectiveTheme: ThemeKey;
  /** The IANA timezone the server judged availability in. */
  timezone: string | null;
  /** Why the effective seasonal theme applies: the person's own choice, or
   * PCC automatic activation (nothing stored). Null for Classic. */
  activation: AppearanceActivation | null;
  /** A seasonal welcome to show on Home, if the server offers one. */
  welcome: AppearanceWelcome | null;
  /** Native iOS icon state is installation-level and out of scope until Phase 6. */
  nativeIcon: "not_managed";
}

export type AppThemeChange = {
  seasonalThemesEnabled?: boolean;
  selectedTheme?: ThemeKey | null;
  /** Acknowledge exactly the seasonal welcome presented: its theme, season
   * and announcement revision (idempotent). */
  acknowledgeWelcome?: Pick<AppearanceWelcome, "theme" | "season_starts_on" | "revision">;
};

/**
 * Why an update was not applied. Nothing about the previous preference
 * changes in any of these cases.
 * - busy: another update is still being saved (duplicate submission).
 * - locked: not included in the active Home's plan.
 * - refused: the server refused the change (e.g. no longer available).
 * - unavailable: App Themes has been switched off.
 * - session: the session or active Home changed, or is not usable.
 * - network: could not be saved (offline, server problem).
 */
export type AppThemeUpdateFailure = "busy" | "locked" | "refused" | "unavailable" | "session" | "network";
export type AppThemeUpdateResult = { ok: true } | { ok: false; reason: AppThemeUpdateFailure };

export interface AppThemeContextValue extends AppThemeState {
  /** Re-resolve now (deduplicated with any request already in flight). */
  refresh: () => Promise<void>;
  /** Save a personal preference for the active Home context. One at a time. */
  update: (change: AppThemeChange) => Promise<AppThemeUpdateResult>;
  /** An update is being saved. */
  updating: boolean;
}

const CLASSIC_STATE: AppThemeState = {
  status: "inactive",
  homeId: null,
  seasonalThemesEnabled: false,
  seasonalThemesSource: "user",
  selectedTheme: null,
  entitled: false,
  themes: [],
  serverEffectiveTheme: null,
  clientSupported: true,
  effectiveTheme: "classic",
  timezone: null,
  activation: null,
  welcome: null,
  nativeIcon: "not_managed",
};

const CLASSIC_VALUE: AppThemeContextValue = {
  ...CLASSIC_STATE,
  refresh: async () => undefined,
  update: async () => ({ ok: false, reason: "session" }),
  updating: false,
};

const AppThemeContext = createContext<AppThemeContextValue>(CLASSIC_VALUE);

type Answer = { appearance: Appearance; receivedAt: number; validMs: number };
type Snapshot = { key: string | null; status: AppThemeStatus; answer: Answer | null };

const INACTIVE: Snapshot = { key: null, status: "inactive", answer: null };
const KEY_SEPARATOR = "\u0000";

/** Monotonic clock: validity must not depend on the device's wall clock. */
function monotonicNow(): number {
  return typeof performance !== "undefined" ? performance.now() : Date.now();
}

function homeFromKey(key: string): string | null {
  return key.split(KEY_SEPARATOR)[1] || null;
}

function answerIsCurrent(snapshot: Snapshot, key: string): boolean {
  const answer = snapshot.answer;
  return (
    snapshot.key === key &&
    snapshot.status === "ready" &&
    answer !== null &&
    monotonicNow() - answer.receivedAt < answer.validMs
  );
}

function useAppThemeState(): AppThemeContextValue {
  const { user, status: authStatus } = useAuth();
  const { activeHomeId } = useActiveHome();
  const { access } = useHomeAccess();
  const userId = authStatus === "ready" ? (user?.id ?? null) : null;
  // Eligibility is always judged in the active Home, so nothing is asked
  // until it is known: without a Home no seasonal theme can apply (Classic),
  // and asking first without one would only cost a second request at startup.
  const key = userId && activeHomeId ? `${userId}${KEY_SEPARATOR}${activeHomeId}` : null;

  const [snapshot, setSnapshot] = useState<Snapshot>(INACTIVE);
  const [updating, setUpdating] = useState(false);
  const keyRef = useRef<string | null>(null);
  const snapshotRef = useRef(snapshot);
  snapshotRef.current = snapshot;
  const inflight = useRef<{ key: string; promise: Promise<void> } | null>(null);
  const mutation = useRef<Promise<AppThemeUpdateResult> | null>(null);
  // Bumped by every applied update, so a read that started earlier can never
  // overwrite the newer, saved state.
  const version = useRef(0);
  // Two independent timers: when to ask again (refresh/prefetch/retry) and when
  // the current answer stops being usable (hard expiry). Asking early never
  // moves the expiry.
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const expiryTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const failures = useRef(0);
  const lastRequestAt = useRef(Number.NEGATIVE_INFINITY);

  const clearTimers = useCallback(() => {
    if (refreshTimer.current !== undefined) clearTimeout(refreshTimer.current);
    if (expiryTimer.current !== undefined) clearTimeout(expiryTimer.current);
    refreshTimer.current = undefined;
    expiryTimer.current = undefined;
  }, []);
  const scheduleRefresh = useCallback((ms: number, run: () => void) => {
    if (refreshTimer.current !== undefined) clearTimeout(refreshTimer.current);
    refreshTimer.current = setTimeout(run, Math.max(0, ms));
  }, []);
  const scheduleExpiry = useCallback((ms: number, run: () => void) => {
    if (expiryTimer.current !== undefined) clearTimeout(expiryTimer.current);
    expiryTimer.current = setTimeout(run, Math.max(0, ms));
  }, []);

  // Indirection so timers and listeners always call the latest closures.
  const loadRef = useRef<() => Promise<void>>(async () => undefined);
  const refreshSoonRef = useRef<() => void>(() => undefined);

  const markExpired = useCallback((forKey: string) => {
    setSnapshot((current) =>
      current.key === forKey && current.status === "ready" ? { ...current, status: "expired" } : current,
    );
  }, []);

  /** Use a verified answer for `forKey` and plan its prefetch and hard expiry. */
  const apply = useCallback(
    (forKey: string, appearance: Appearance) => {
      failures.current = 0;
      const validMs = validityMs(appearance);
      setSnapshot({
        key: forKey,
        status: validMs > 0 ? "ready" : "expired",
        answer: { appearance, receivedAt: monotonicNow(), validMs },
      });
      // Hard boundary: at the end of validity the answer stops being used
      // (Classic), whatever else happens.
      scheduleExpiry(validMs, () => {
        markExpired(forKey);
        refreshSoonRef.current();
      });
      // Ask again shortly before that boundary so a still-eligible answer is
      // replaced without a Classic flash. Only when there is room for it; a
      // short validity (e.g. a local midnight boundary) just expires.
      const prefetchAt = validMs - PREFETCH_LEAD_MS;
      if (prefetchAt >= MIN_REFRESH_MS) {
        scheduleRefresh(prefetchAt, () => void loadRef.current());
      } else if (refreshTimer.current !== undefined) {
        clearTimeout(refreshTimer.current);
        refreshTimer.current = undefined;
      }
    },
    [markExpired, scheduleExpiry, scheduleRefresh],
  );

  const load = useCallback((): Promise<void> => {
    const requestKey = keyRef.current;
    if (!requestKey) return Promise.resolve();
    // Coalesce: one request per (session, Home) at a time.
    if (inflight.current?.key === requestKey) return inflight.current.promise;
    lastRequestAt.current = monotonicNow();
    const startedAtVersion = version.current;
    // Started inside a promise so even a synchronous failure (e.g. an older
    // client without this method) becomes an ordinary, handled Classic fallback.
    const promise = Promise.resolve()
      .then(() => api.appearance(homeFromKey(requestKey)))
      .then((raw: unknown) => {
        if (keyRef.current !== requestKey) return; // another session or Home now
        if (version.current !== startedAtVersion) return; // a saved update is newer
        const appearance = parseAppearance(raw);
        if (!appearance) throw new Error("Malformed appearance response");
        apply(requestKey, appearance);
      })
      .catch((error: unknown) => {
        if (keyRef.current !== requestKey) return;
        const failure = classifyFailure(error);
        if (failure === "transient" && answerIsCurrent(snapshotRef.current, requestKey)) {
          // A still-valid, verified answer stays in use until its own hard
          // expiry (already scheduled); just try again later.
          failures.current += 1;
          scheduleRefresh(retryDelayMs(failures.current), () => void loadRef.current());
          return;
        }
        // Feature off (404), session not usable, or nothing valid to keep:
        // Classic now. Emergency switch-off takes effect immediately.
        clearTimers();
        setSnapshot({ key: requestKey, status: failure === "unavailable" ? "unavailable" : "error", answer: null });
        if (failure === "transient") {
          failures.current += 1;
          scheduleRefresh(retryDelayMs(failures.current), () => void loadRef.current());
        }
        // Feature off or session not usable: no timer. Re-resolved by a
        // session/Home change, a resume, or the shared Home access showing a
        // plan or App Themes availability change.
      })
      .finally(() => {
        if (inflight.current?.promise === promise) inflight.current = null;
      });
    inflight.current = { key: requestKey, promise };
    return promise;
  }, [apply, clearTimers, scheduleRefresh]);
  loadRef.current = load;

  const refreshSoon = useCallback(() => {
    const since = monotonicNow() - lastRequestAt.current;
    if (since >= MIN_REFRESH_MS) void loadRef.current();
    else scheduleRefresh(MIN_REFRESH_MS - since, () => void loadRef.current());
  }, [scheduleRefresh]);
  refreshSoonRef.current = refreshSoon;

  // Session or Home changed: drop everything at once (Classic), then resolve.
  useEffect(() => {
    keyRef.current = key;
    clearTimers();
    failures.current = 0;
    lastRequestAt.current = Number.NEGATIVE_INFINITY;
    if (!key) {
      setSnapshot(INACTIVE);
      return;
    }
    setSnapshot({ key, status: "loading", answer: null });
    void loadRef.current();
    return () => {
      clearTimers();
    };
  }, [key, clearTimers]);

  // Unmount: discard anything still in flight.
  useEffect(
    () => () => {
      keyRef.current = null;
      clearTimers();
    },
    [clearTimers],
  );

  // Existing reconciliation: the shared, already-cached Home access for the
  // active Home (revalidated by HomeAccessProvider on every foreground) is
  // watched for a plan change (checkout, complimentary change, sponsorship)
  // or for App Themes being switched on or off in PCC. Either re-resolves
  // once. Watching it costs no request, and nothing polls a disabled feature.
  const billing = access.state === "ready" ? access.value.billing : null;
  const appThemesOn = access.state === "ready" ? featureEnabled(access.value.features, "app_themes") : null;
  const reconcileSignature = billing
    ? `${billing.effective_plan}|${billing.status}|${billing.family_access}|${appThemesOn}`
    : null;
  const lastSignature = useRef<{ key: string; signature: string } | null>(null);
  useEffect(() => {
    if (!key || !reconcileSignature) return;
    const previous = lastSignature.current;
    lastSignature.current = { key, signature: reconcileSignature };
    if (previous && previous.key === key && previous.signature !== reconcileSignature) {
      void loadRef.current();
    }
  }, [key, reconcileSignature]);

  // Foreground/resume (browser visibility, native app state) and reconnect.
  useEffect(() => {
    const onResume = () => {
      const current = snapshotRef.current;
      if (!keyRef.current || current.key !== keyRef.current) return;
      const answer = current.answer;
      const expired =
        answer !== null && current.status === "ready" && monotonicNow() - answer.receivedAt >= answer.validMs;
      if (expired) markExpired(current.key);
      if (expired || monotonicNow() - lastRequestAt.current >= RESUME_MIN_INTERVAL_MS) {
        refreshSoonRef.current();
      }
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") onResume();
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onResume);
    const nativeListener = isNativeShell()
      ? App.addListener("appStateChange", ({ isActive }) => {
          if (isActive) onResume();
        })
      : undefined;
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onResume);
      void nativeListener?.then((handle) => handle.remove()).catch(() => undefined);
    };
  }, [markExpired]);

  const refresh = useCallback(() => load(), [load]);

  const update = useCallback(
    (change: AppThemeChange): Promise<AppThemeUpdateResult> => {
      const requestKey = keyRef.current;
      if (!requestKey) return Promise.resolve({ ok: false, reason: "session" });
      if (mutation.current) return Promise.resolve({ ok: false, reason: "busy" });
      const body: AppearanceUpdate = { home_id: homeFromKey(requestKey) };
      if (change.seasonalThemesEnabled !== undefined) body.seasonal_themes_enabled = change.seasonalThemesEnabled;
      if ("selectedTheme" in change) body.selected_theme = change.selectedTheme ?? null;
      if (change.acknowledgeWelcome) {
        body.welcome_acknowledged = change.acknowledgeWelcome.theme;
        body.welcome_season_starts_on = change.acknowledgeWelcome.season_starts_on;
        body.welcome_revision = change.acknowledgeWelcome.revision ?? 0;
      }
      setUpdating(true);
      const promise: Promise<AppThemeUpdateResult> = Promise.resolve()
        .then(() => api.updateAppearance(body))
        .then((raw: unknown): AppThemeUpdateResult => {
          if (keyRef.current !== requestKey) return { ok: false, reason: "session" };
          const appearance = parseAppearance(raw);
          if (!appearance) throw new Error("Malformed appearance response");
          version.current += 1;
          apply(requestKey, appearance);
          return { ok: true };
        })
        .catch((error: unknown): AppThemeUpdateResult => {
          if (keyRef.current !== requestKey) return { ok: false, reason: "session" };
          // The previous preference stays exactly as it was in every case.
          if (error instanceof ApiError) {
            if (error.status === 403 && error.code === "plan_feature_unavailable") {
              void loadRef.current(); // the plan may have changed: re-read it
              return { ok: false, reason: "locked" };
            }
            if (error.status === 409) {
              void loadRef.current();
              return { ok: false, reason: "refused" };
            }
            if (error.status === 404) {
              clearTimers();
              setSnapshot({ key: requestKey, status: "unavailable", answer: null });
              return { ok: false, reason: "unavailable" };
            }
            if (error.status === 401 || error.status === 403) return { ok: false, reason: "session" };
          }
          return { ok: false, reason: "network" };
        })
        .finally(() => {
          mutation.current = null;
          setUpdating(false);
        });
      mutation.current = promise;
      return promise;
    },
    [apply, clearTimers],
  );

  return useMemo<AppThemeContextValue>(() => {
    const actions = { refresh, update, updating };
    // Only an answer for the *current* session and Home is ever used.
    const current = snapshot.key !== null && snapshot.key === key ? snapshot : null;
    if (!current) return { ...CLASSIC_STATE, status: key ? "loading" : "inactive", ...actions };
    const appearance = current.status === "ready" ? current.answer?.appearance ?? null : null;
    if (!appearance) {
      return { ...CLASSIC_STATE, status: current.status, homeId: homeFromKey(current.key ?? ""), ...actions };
    }
    const serverEffective = appearance.effective_theme;
    return {
      status: "ready",
      homeId: homeFromKey(current.key ?? ""),
      seasonalThemesEnabled: appearance.seasonal_themes_enabled,
      seasonalThemesSource: appearance.seasonal_themes_source ?? "user",
      selectedTheme: appearance.selected_theme,
      entitled: appearance.seasonal_themes_entitled,
      themes: appearance.themes,
      serverEffectiveTheme: serverEffective,
      clientSupported: isClientSupported(serverEffective),
      effectiveTheme: supportedTheme(serverEffective),
      timezone: appearance.timezone,
      activation: appearance.activation ?? null,
      // Only a welcome this build can draw the theme for.
      welcome: appearance.welcome && isClientSupported(appearance.welcome.theme) ? appearance.welcome : null,
      nativeIcon: "not_managed",
      ...actions,
    };
  }, [snapshot, key, refresh, update, updating]);
}

export function AppThemeProvider({ children }: { children: React.ReactNode }) {
  const value = useAppThemeState();
  return createElement(AppThemeContext.Provider, { value }, children);
}

/** The shell's theme state. Outside the provider (PCC, public pages) this is Classic. */
export function useAppTheme(): AppThemeContextValue {
  return useContext(AppThemeContext);
}

/** The assets the consumer shell's branding slots should draw right now. */
export function useThemePresentation(): ThemePresentation {
  return presentationFor(useAppTheme().effectiveTheme);
}
