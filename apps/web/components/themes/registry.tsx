import type { ComponentType } from "react";
import type { ThemeKey } from "@mykhaya/shared-types";
import { HeaderBotanical } from "../header-botanical";
import { HeroFlower } from "../hero-flower";
import { CLASSIC_LOGO_SRC } from "../logo";
import {
  CHRISTMAS_LOGO_SRC,
  ChristmasHeaderEvergreen,
  ChristmasHeroTree,
  ChristmasHomeTree,
} from "./christmas";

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
