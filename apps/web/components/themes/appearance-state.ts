import { ApiError } from "@mykhaya/api-client";
import type {
  Appearance,
  AppearanceThemeOption,
  AppearanceWelcome,
  SeasonalThemesSource,
  ThemeKey,
} from "@mykhaya/shared-types";

/** Upper bound on how long one answer may be relied on (server MAX_EVALUATION_TTL). */
export const MAX_VALIDITY_MS = 15 * 60 * 1000;
/** Never re-ask sooner than this after an answer that is already expired on arrival. */
export const MIN_REFRESH_MS = 30 * 1000;
/**
 * Ask again this long before an answer's hard expiry, so a still-valid theme
 * is replaced without a Classic flash. The expiry itself never moves.
 */
export const PREFETCH_LEAD_MS = 30 * 1000;
/** A resume (foreground/visibility) only re-asks if the last request is older than this. */
export const RESUME_MIN_INTERVAL_MS = 60 * 1000;
/** Retry backoff after a transient failure: 30 s doubling to at most 15 minutes. */
export function retryDelayMs(failures: number): number {
  return Math.min(MIN_REFRESH_MS * 2 ** Math.max(0, failures - 1), MAX_VALIDITY_MS);
}

const THEME_KEYS: readonly ThemeKey[] = ["classic", "christmas"];

function isThemeKey(value: unknown): value is ThemeKey {
  return typeof value === "string" && (THEME_KEYS as readonly string[]).includes(value);
}

function isInstant(value: unknown): value is string {
  return typeof value === "string" && Number.isFinite(Date.parse(value));
}

function isLocalDate(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value));
}

function isOption(value: unknown): value is AppearanceThemeOption {
  if (!value || typeof value !== "object") return false;
  const option = value as Record<string, unknown>;
  return (
    typeof option.key === "string" &&
    typeof option.name === "string" &&
    typeof option.seasonal === "boolean" &&
    typeof option.available === "boolean" &&
    (option.available_until === null || isInstant(option.available_until)) &&
    (option.locked === undefined || typeof option.locked === "boolean") &&
    (option.availability_reason === undefined || typeof option.availability_reason === "string") &&
    (option.available_from === undefined || option.available_from === null || isLocalDate(option.available_from))
  );
}

/**
 * Validate a response before trusting any of it. Anything malformed or from
 * an unknown contract returns null, which the provider treats as Classic.
 * Unknown theme keys inside `themes` are tolerated (a newer server may list
 * themes this build cannot draw); an unknown *effective* key is not.
 */
/** A well-formed seasonal welcome, or null (never fails the whole answer). */
function parseWelcome(value: unknown): AppearanceWelcome | null {
  if (!value || typeof value !== "object") return null;
  const welcome = value as Record<string, unknown>;
  if (
    !isThemeKey(welcome.theme) ||
    welcome.theme === "classic" ||
    typeof welcome.season_starts_on !== "string" ||
    !(welcome.mode === "invite" || welcome.mode === "automatic") ||
    typeof welcome.title !== "string" ||
    typeof welcome.message !== "string" ||
    !welcome.title.trim()
  ) {
    return null;
  }
  // Missing (an older server) or malformed: the original welcome.
  const revision =
    typeof welcome.revision === "number" && Number.isInteger(welcome.revision) && welcome.revision >= 0
      ? welcome.revision
      : 0;
  return {
    theme: welcome.theme,
    season_starts_on: welcome.season_starts_on,
    mode: welcome.mode,
    revision,
    // Plain text, rendered as text only; bounded so a long override cannot
    // break the sheet.
    title: welcome.title.slice(0, 200),
    message: welcome.message.slice(0, 1000),
  };
}

export function parseAppearance(value: unknown): Appearance | null {
  if (!value || typeof value !== "object") return null;
  const body = value as Record<string, unknown>;
  if (
    typeof body.seasonal_themes_enabled !== "boolean" ||
    typeof body.seasonal_themes_entitled !== "boolean" ||
    !(body.selected_theme === null || isThemeKey(body.selected_theme)) ||
    !isThemeKey(body.effective_theme) ||
    !Array.isArray(body.themes) ||
    !body.themes.every(isOption) ||
    !isInstant(body.evaluated_at) ||
    !isInstant(body.valid_until) ||
    typeof body.timezone !== "string"
  ) {
    return null;
  }
  return {
    seasonal_themes_enabled: body.seasonal_themes_enabled,
    seasonal_themes_entitled: body.seasonal_themes_entitled,
    selected_theme: body.selected_theme,
    effective_theme: body.effective_theme,
    themes: body.themes.map((option) => ({
      ...option,
      locked: option.locked ?? false,
    })),
    evaluated_at: body.evaluated_at,
    valid_until: body.valid_until,
    timezone: body.timezone,
    activation: body.activation === "selection" || body.activation === "automatic" ? body.activation : null,
    welcome: parseWelcome(body.welcome),
    seasonal_themes_source: parseSource(body.seasonal_themes_source),
  };
}

/** An older server sends no source; an unknown one is treated as the
 * person's own (the conservative reading: nothing was decided for them). */
function parseSource(value: unknown): SeasonalThemesSource {
  return value === "platform_default" || value === "administrative_enablement" ? value : "user";
}

/**
 * How long this answer may be used, measured from receipt with a monotonic
 * clock. It is the server's own (valid_until − evaluated_at), so device clock
 * skew can never extend it, clamped to [0, MAX_VALIDITY_MS].
 */
export function validityMs(appearance: Appearance): number {
  const span = Date.parse(appearance.valid_until) - Date.parse(appearance.evaluated_at);
  if (!Number.isFinite(span) || span <= 0) return 0;
  return Math.min(span, MAX_VALIDITY_MS);
}

export type AppearanceFailure = "unavailable" | "unauthenticated" | "transient";

/**
 * - 404: the App Themes capability is switched off — expected, not an error,
 *   and never retried on a timer.
 * - 401/403: the session (or its CSRF state) is not usable — the auth layer
 *   owns that; never retried on a timer.
 * - anything else (network, 5xx, malformed): transient, retried with backoff.
 */
export function classifyFailure(error: unknown): AppearanceFailure {
  if (error instanceof ApiError) {
    if (error.status === 404) return "unavailable";
    if (error.status === 401 || error.status === 403) return "unauthenticated";
  }
  return "transient";
}
