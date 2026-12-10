import type { ComponentType } from "react";
import type { ThemeKey } from "@mykhaya/shared-types";
import { HeaderBotanical } from "../header-botanical";
import { HeroFlower } from "../hero-flower";
import { CLASSIC_LOGO_SRC } from "../logo";
import {
  CHRISTMAS_LOGO_SRC,
  ChristmasCountdownPill,
  ChristmasHeaderEvergreen,
  ChristmasHeroTree,
  ChristmasHomeTree,
  ChristmasTreeMini,
  FIRST_SNOW_FIELD_CLASS,
  MistletoeIcon,
} from "./christmas";
import type { CountdownTarget } from "./seasonal-countdown";

/**
 * The client's own theme registry: the themes this build has assets for.
 *
 * A theme is a decorative skin applied through the existing branding slots
 * (header mark, header decoration, More hero decoration). It never supplies
 * layout, typography, colours or components of its own. Classic is the
 * permanent default and uses the exact existing assets.
 *
 * A seasonal theme is added here only with Owner-approved artwork (Christmas:
 * Phase 5). The server may report a seasonal effective theme that a build
 * cannot draw (an older build, or a theme added later); that resolves to
 * Classic (client asset compatibility rule, docs/architecture/app-themes.md).
 */
export interface ThemePresentation {
  key: ThemeKey;
  /** Source for the Logo mark in the consumer shell's branding slots. */
  logoSrc: string;
  /** The decorative watermark inside .app-header (aria-hidden, clipped). */
  HeaderDecoration: ComponentType;
  /** The decorative illustration inside the More hero (aria-hidden, clipped). */
  HeroDecoration: ComponentType;
  /**
   * Optional decoration beside the Home hero's family avatars (aria-hidden,
   * out of flow, never moves anything). Classic has none, so Classic's Home
   * renders exactly as before.
   */
  HomeHeroDecoration?: ComponentType;
  /**
   * Optional class for the green fields (.app-header, .home-hero,
   * .more-hero): a decorative CSS background layer only (app/styles.css,
   * keyed to the class). No element is added and nothing moves.
   */
  greenFieldClass?: string;
  /** Optional mark in place of the Home greeting's leaf (🌿). */
  GreetingMark?: ComponentType;
  /**
   * Optional countdown under the Home date, counted in the household's
   * timezone. Shown only while there are days left.
   */
  homeCountdown?: { target: CountdownTarget; Pill: ComponentType<{ count: number }> };
  /**
   * Optional Month view treatment of one holiday: on `monthDay` (MM-DD),
   * when the household's own holiday on that date `matches`, the cell gets
   * this decoration (in place of the default emoji), its tint and a short
   * or full label depending on the layout.
   */
  holidayCell?: {
    monthDay: string;
    matches: (label: string) => boolean;
    Decoration: ComponentType;
    shortLabel: string;
    fullLabel: string;
  };
}

export const CLASSIC_PRESENTATION: ThemePresentation = {
  key: "classic",
  logoSrc: CLASSIC_LOGO_SRC,
  HeaderDecoration: HeaderBotanical,
  HeroDecoration: HeroFlower,
};

export const CHRISTMAS_PRESENTATION: ThemePresentation = {
  key: "christmas",
  logoSrc: CHRISTMAS_LOGO_SRC,
  HeaderDecoration: ChristmasHeaderEvergreen,
  HeroDecoration: ChristmasHeroTree,
  HomeHeroDecoration: ChristmasHomeTree,
  // First Snow: part of Christmas, not a separate theme.
  greenFieldClass: FIRST_SNOW_FIELD_CLASS,
  GreetingMark: MistletoeIcon,
  homeCountdown: { target: { month: 12, day: 25 }, Pill: ChristmasCountdownPill },
  holidayCell: {
    monthDay: "12-25",
    matches: (label) => label.toLowerCase().includes("christmas"),
    Decoration: ChristmasTreeMini,
    shortLabel: "Christmas",
    fullLabel: "Christmas Day",
  },
};

const CLIENT_THEMES: Readonly<Partial<Record<ThemeKey, ThemePresentation>>> = {
  classic: CLASSIC_PRESENTATION,
  christmas: CHRISTMAS_PRESENTATION,
};

/** The theme this client can actually draw for a server-reported key. */
export function supportedTheme(key: unknown): ThemeKey {
  return typeof key === "string" && Object.prototype.hasOwnProperty.call(CLIENT_THEMES, key)
    ? (key as ThemeKey)
    : "classic";
}

export function isClientSupported(key: unknown): boolean {
  return typeof key === "string" && Object.prototype.hasOwnProperty.call(CLIENT_THEMES, key);
}

export function presentationFor(key: ThemeKey): ThemePresentation {
  return CLIENT_THEMES[key] ?? CLASSIC_PRESENTATION;
}
