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
  /** Seasonal themes: the month they normally run in and its wording. */
  season?: { month: number; label: string };
}

/** Display copy for registered themes only. Nothing unregistered is listed. */
export const THEME_CATALOGUE: Readonly<Record<ThemeKey, ThemeCatalogueEntry>> = {
  classic: {
    description: "The standard MyKhaya look. Always available, on every plan.",
    standard: true,
  },
  christmas: {
    description: "A festive touch for the Christmas season.",
    season: { month: 12, label: "Available each year from 1 December to 31 December." },
  },
};

export const INCLUDED_WITH_PLANS = "Included with Family and Ultimate.";

export type ThemeSituation =
  /** Classic, or a seasonal theme in use right now. */
  | "in_use"
  /** Can be chosen now. */
  | "selectable"
  /** Seasonal themes are switched off in the person's preferences. */
  | "seasonal_off"
  /** Not included in the active Home's plan. */
  | "locked"
  /** Outside its season. */
  | "out_of_season"
  /** In season but not being offered at the moment (switched off by MyKhaya). */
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
  now: Date;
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

function localMonth(now: Date, timezone: string | null): number {
  const month = new Intl.DateTimeFormat("en-GB", {
    month: "numeric",
    ...(timezone ? { timeZone: timezone } : {}),
  }).format(now);
  return Number(month);
}

export function themeStatus(option: AppearanceThemeOption, context: ThemeContext): ThemeStatus {
  const catalogue = THEME_CATALOGUE[option.key];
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
  const availability = option.available
    ? option.available_until
      ? `Available until ${lastDay(option.available_until, context.timezone) ?? "the end of the season"}.`
      : "Available now."
    : (catalogue?.season?.label ?? null);
  const status = (situation: ThemeSituation, label: string, canSelect = false): ThemeStatus => ({
    situation,
    label,
    availability,
    canSelect,
  });
  if (option.locked || !context.entitled) return status("locked", INCLUDED_WITH_PLANS);
  if (!option.available) {
    const inSeason = catalogue?.season ? localMonth(context.now, context.timezone) === catalogue.season.month : false;
    return inSeason
      ? status("not_offered", "Not available at the moment.")
      : status("out_of_season", "Not in season right now.");
  }
  const supported = isClientSupported(option.key);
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
