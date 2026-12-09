import type { AppearanceThemeOption, ThemeKey } from "@mykhaya/shared-types";
import { isClientSupported } from "./registry";

/**
 * User-facing wording for the App Themes page and the Profile preference.
 *
 * Pure: everything is derived from the provider's server-backed state, so
 * the page never decides eligibility itself (the API stays the authority)
 * and never shows raw keys, codes or HTTP errors.
 */

export interface ThemeCatalogueEntry {
  description: string;
  /** Classic: the permanent, standard theme. */
  standard?: boolean;
}

/** Display copy for registered themes only. Nothing unregistered is listed. */
export const THEME_CATALOGUE: Readonly<Record<ThemeKey, ThemeCatalogueEntry>> = {
  classic: {
    description: "The standard MyKhaya look. Always available, on every plan.",
    standard: true,
  },
  christmas: {
    description: "A festive touch for the Christmas season.",
  },
};

export const INCLUDED_WITH_PLANS = "Included with Family and Ultimate.";

/** Page copy for the grouped App Themes page (standard and seasonal). */
export const APP_THEMES_COPY = {
  standardHeading: "Standard themes",
  standardSubtext: "Your everyday look. Always available, on every plan.",
  seasonalHeading: "Seasonal themes",
  seasonalSubtext: "Limited-time looks. When a season ends, MyKhaya goes back to your standard theme.",
  seasonalSwitchLabel: "Use seasonal themes",
  seasonalOff: "Turn on to choose seasonal themes",
  seasonalFooter: `Personal to you: it doesn't change MyKhaya for others in your Home. ${INCLUDED_WITH_PLANS}`,
  showStandard: "Show my standard theme instead",
  standardSubtitle: "Your standard theme.",
  inUse: "In use",
  /** A seasonal row while the Home's plan doesn't include seasonal themes. */
  lockedPreview: "Preview",
  /** Read after "Preview" by assistive technology. */
  lockedPreviewHidden: ` only. ${INCLUDED_WITH_PLANS}`,
} as const;

/**
 * "Showing now" subtitle for the theme actually drawn. A seasonal theme's
 * end comes only from the server's `available_until` (never the device's
 * date). Until a separate standard-theme choice exists, the fallback after
 * a season is always Classic.
 */
export function showingNowSubtitle(option: AppearanceThemeOption | undefined, timezone: string | null): string {
  if (!option?.seasonal) return APP_THEMES_COPY.standardSubtitle;
  const until = option.available_until ? lastDay(option.available_until, timezone) : null;
  return until
    ? `Seasonal, until ${until}. Then back to Classic MyKhaya.`
    : "Seasonal. Then back to Classic MyKhaya.";
}

/**
 * Shown only when MyKhaya switched a seasonal theme on for everyone
 * (automatic activation, nothing stored). Only then does returning to the
 * standard theme reliably keep it off for the rest of the season; a
 * person's own choice is simply cleared, so it is not claimed there.
 */
export function automaticActivationNote(themeName: string): string {
  return (
    `MyKhaya has switched ${themeName} on for this season. Choose “${APP_THEMES_COPY.showStandard}” ` +
    `if you'd prefer your standard look; ${themeName} then stays off for the rest of the season.`
  );
}

export type ThemeSituation =
  /** Classic, or a seasonal theme in use right now. */
  | "in_use"
  /** Can be chosen now. */
  | "selectable"
  /** Seasonal themes are switched off in the person's preferences. */
  | "seasonal_off"
  /** Not included in the active Home's plan. */
  | "locked"
  /** Not available today; MyKhaya has scheduled it for a later date. */
  | "out_of_season"
  /** Not being offered at the moment (switched off, or nothing scheduled). */
  | "not_offered"
  /** Chosen and eligible, but this version of the app cannot show it yet. */
  | "saved_not_shown"
  /** Eligible, but this version of the app cannot show it yet. */
  | "not_in_this_version";

export interface ThemeStatus {
  situation: ThemeSituation;
  /** Short status shown with the theme. */
  label: string;
  /** Availability line for seasonal themes. */
  availability: string | null;
  /** Whether a "choose" action may be offered. */
  canSelect: boolean;
}

export interface ThemeContext {
  seasonalThemesEnabled: boolean;
  selectedTheme: ThemeKey | null;
  entitled: boolean;
  effectiveTheme: ThemeKey;
  timezone: string | null;
}

function lastDay(availableUntil: string, timezone: string | null): string | null {
  const end = Date.parse(availableUntil);
  if (!Number.isFinite(end)) return null;
  // The server's boundary is exclusive (local midnight); show the last day.
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "long",
    ...(timezone ? { timeZone: timezone } : {}),
  }).format(new Date(end - 1));
}

/** A server local date (YYYY-MM-DD) as "1 December". Already local: no
 * timezone conversion is applied. */
function localDay(value: string | null | undefined): string | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = Date.parse(`${value}T00:00:00Z`);
  if (!Number.isFinite(parsed)) return null;
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" }).format(
    new Date(parsed),
  );
}

export function themeStatus(option: AppearanceThemeOption, context: ThemeContext): ThemeStatus {
  if (!option.seasonal) {
    // Classic is "in use" only when nothing else is chosen. With a seasonal
    // choice saved (even one this version cannot show yet), choosing Classic
    // is how that choice is cleared, so it stays selectable.
    const inUse = context.effectiveTheme === option.key && context.selectedTheme === null;
    return {
      situation: inUse ? "in_use" : "selectable",
      label: inUse ? "In use" : "Standard theme",
      availability: null,
      canSelect: !inUse,
    };
  }
  // Availability wording comes only from the server's answer (never from
  // the device's date): the current window's end, or the next scheduled day.
  const from = localDay(option.available_from);
  const availability = option.available
    ? option.available_until
      ? `Available until ${lastDay(option.available_until, context.timezone) ?? "the end of the season"}.`
      : "Available now."
    : from
      ? `Available from ${from}.`
      : null;
  const status = (situation: ThemeSituation, label: string, canSelect = false): ThemeStatus => ({
    situation,
    label,
    availability,
    canSelect,
  });
  if (option.locked || !context.entitled || option.availability_reason === "subscription_restricted") {
    return status("locked", INCLUDED_WITH_PLANS);
  }
  if (!option.available) {
    // The server's reason decides; an unknown or missing reason (an older
    // or newer server) reads as "not available right now".
    return option.availability_reason === "scheduled" && from
      ? status("out_of_season", "Not in season right now.")
      : status("not_offered", "Not available at the moment.");
  }
  const supported = isClientSupported(option.key);
  // Shown without a stored choice: switched on for everyone this season by
  // MyKhaya (automatic activation). "Use Classic" switches it off.
  if (supported && context.selectedTheme === null && context.effectiveTheme === option.key) {
    return status("in_use", "On for this season");
  }
  if (context.selectedTheme === option.key) {
    return supported && context.effectiveTheme === option.key
      ? status("in_use", "In use")
      : status("saved_not_shown", "Chosen. Coming soon to this version of MyKhaya.");
  }
  if (!context.seasonalThemesEnabled) return status("seasonal_off", "Turn on seasonal themes to choose this.");
  if (!supported) return status("not_in_this_version", "Coming soon to this version of MyKhaya.");
  return status("selectable", "Ready to choose", true);
}

/** Friendly wording for a failed save. */
export function updateFailureMessage(reason: string): string | null {
  switch (reason) {
    case "busy":
      return null;
    case "locked":
      return "Seasonal themes are included with Family and Ultimate.";
    case "refused":
      return "That theme can't be chosen right now.";
    case "unavailable":
      return "App Themes isn't available at the moment.";
    default:
      return "We couldn't save your change. Please try again.";
  }
}
