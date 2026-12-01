import { describe, expect, it } from "vitest";
import { ApiError } from "@mykhaya/api-client";
import {
  MAX_VALIDITY_MS,
  MIN_REFRESH_MS,
  classifyFailure,
  parseAppearance,
  retryDelayMs,
  validityMs,
} from "./appearance-state";
import {
  CHRISTMAS_PRESENTATION,
  CLASSIC_PRESENTATION,
  isClientSupported,
  presentationFor,
  supportedTheme,
} from "./registry";
import {
  CHRISTMAS_LOGO_SRC,
  ChristmasHeaderEvergreen,
  ChristmasHeroTree,
  ChristmasHomeTree,
} from "./christmas";
import { HeaderBotanical } from "../header-botanical";
import { HeroFlower } from "../hero-flower";
import { CLASSIC_LOGO_SRC } from "../logo";

const SAMPLE = {
  seasonal_themes_enabled: true,
  seasonal_themes_entitled: true,
  selected_theme: "christmas",
  effective_theme: "christmas",
  themes: [
    { key: "classic", name: "Classic MyKhaya", seasonal: false, available: true, available_until: null, locked: false },
    {
      key: "christmas",
      name: "Christmas",
      seasonal: true,
      available: true,
      available_until: "2027-01-01T00:00:00Z",
      locked: false,
    },
  ],
  evaluated_at: "2026-12-10T09:00:00Z",
  valid_until: "2026-12-10T09:15:00Z",
  timezone: "Europe/London",
};

describe("parseAppearance", () => {
  it("accepts the backend contract", () => {
    expect(parseAppearance(SAMPLE)).toEqual(SAMPLE);
  });

  it.each([
    ["null", null],
    ["a string", "christmas"],
    ["an unknown effective theme", { ...SAMPLE, effective_theme: "halloween" }],
    ["markup as a theme", { ...SAMPLE, effective_theme: "<script>" }],
    ["an unknown selected theme", { ...SAMPLE, selected_theme: "halloween" }],
    ["a missing entitlement flag", { ...SAMPLE, seasonal_themes_entitled: undefined }],
    ["a bad instant", { ...SAMPLE, valid_until: "soon" }],
    ["themes not a list", { ...SAMPLE, themes: {} }],
    ["a malformed option", { ...SAMPLE, themes: [{ key: "classic" }] }],
  ])("rejects %s (treated as Classic)", (_label, value) => {
    expect(parseAppearance(value)).toBeNull();
  });

  it("tolerates listed themes this build does not know, and defaults a missing lock", () => {
    const newer = {
      ...SAMPLE,
      themes: [...SAMPLE.themes, { key: "spring", name: "Spring", seasonal: true, available: false, available_until: null }],
    };
    const parsed = parseAppearance(newer);
    expect(parsed?.themes.at(-1)).toMatchObject({ key: "spring", locked: false });
  });

  it("accepts the Phase 4 reason fields, and their absence (an older server)", () => {
    const withReason = {
      ...SAMPLE,
      themes: SAMPLE.themes.map((option) => ({ ...option, availability_reason: "scheduled", available_from: "2027-12-01" })),
    };
    expect(parseAppearance(withReason)?.themes[1]).toMatchObject({ availability_reason: "scheduled", available_from: "2027-12-01" });
    expect(parseAppearance({ ...SAMPLE, themes: SAMPLE.themes.map((option) => ({ ...option, available_from: null })) })).not.toBeNull();
    expect(parseAppearance(SAMPLE)).not.toBeNull();
  });

  it.each([
    ["a non-string reason", { availability_reason: 3 }],
    ["an instant instead of a local date", { available_from: "2027-12-01T00:00:00Z" }],
  ])("rejects %s (treated as Classic)", (_label, extra) => {
    expect(parseAppearance({ ...SAMPLE, themes: [{ ...SAMPLE.themes[0], ...extra }] })).toBeNull();
  });
});

describe("validityMs", () => {
  it("uses the server's own span, not the device clock", () => {
    expect(validityMs(SAMPLE as never)).toBe(15 * 60 * 1000);
  });

  it("is clamped to the 15-minute maximum and never negative", () => {
    expect(validityMs({ ...SAMPLE, valid_until: "2026-12-11T09:00:00Z" } as never)).toBe(MAX_VALIDITY_MS);
    expect(validityMs({ ...SAMPLE, valid_until: "2026-12-10T08:00:00Z" } as never)).toBe(0);
    expect(validityMs({ ...SAMPLE, valid_until: SAMPLE.evaluated_at } as never)).toBe(0);
  });
});

describe("classifyFailure", () => {
  it("treats a disabled feature as expected unavailability, not an error", () => {
    expect(classifyFailure(new ApiError(404, "Not found"))).toBe("unavailable");
  });

  it("leaves session problems to the auth layer", () => {
    expect(classifyFailure(new ApiError(401, "Sign in"))).toBe("unauthenticated");
    expect(classifyFailure(new ApiError(403, "Forbidden", "plan_feature_unavailable"))).toBe("unauthenticated");
  });

  it("retries network, server and malformed-response failures", () => {
    expect(classifyFailure(new TypeError("Failed to fetch"))).toBe("transient");
    expect(classifyFailure(new ApiError(503, "Down"))).toBe("transient");
    expect(classifyFailure(new Error("Malformed appearance response"))).toBe("transient");
  });

  it("backs off from 30 seconds to at most 15 minutes", () => {
    expect([1, 2, 3, 6, 20].map(retryDelayMs)).toEqual([
      MIN_REFRESH_MS,
      MIN_REFRESH_MS * 2,
      MIN_REFRESH_MS * 4,
      MAX_VALIDITY_MS,
      MAX_VALIDITY_MS,
    ]);
  });
});

describe("client theme registry", () => {
  it("draws Classic with the exact existing assets", () => {
    expect(CLASSIC_PRESENTATION.logoSrc).toBe(CLASSIC_LOGO_SRC);
    expect(CLASSIC_LOGO_SRC).toBe("/images/mykhaya-logo.png");
    expect(CLASSIC_PRESENTATION.HeaderDecoration).toBe(HeaderBotanical);
    expect(CLASSIC_PRESENTATION.HeroDecoration).toBe(HeroFlower);
  });

  it("has no Home hero decoration for Classic, so Classic's Home is unchanged", () => {
    expect(CLASSIC_PRESENTATION.HomeHeroDecoration).toBeUndefined();
  });

  it("draws Christmas with the approved assets, through the same slots", () => {
    expect(isClientSupported("christmas")).toBe(true);
    expect(supportedTheme("christmas")).toBe("christmas");
    expect(presentationFor("christmas")).toBe(CHRISTMAS_PRESENTATION);
    expect(CHRISTMAS_PRESENTATION).toEqual({
      key: "christmas",
      logoSrc: CHRISTMAS_LOGO_SRC,
      HeaderDecoration: ChristmasHeaderEvergreen,
      HeroDecoration: ChristmasHeroTree,
      HomeHeroDecoration: ChristmasHomeTree,
    });
    // The derived, bundled same-origin asset; never the supplied source
    // artwork (public/images/theme/) or anything remote.
    expect(CHRISTMAS_LOGO_SRC).toMatch(/^\/[^/].*christmas-logo.*\.png$/);
    expect(CHRISTMAS_LOGO_SRC).not.toMatch(/images\/theme\/|Christmas-(Light|Dark)/);
  });

  it("draws Classic for anything it has no assets for", () => {
    expect(isClientSupported("classic")).toBe(true);
    expect(presentationFor("classic")).toBe(CLASSIC_PRESENTATION);
    for (const key of ["halloween", "Christmas", "", null, undefined, "__proto__", "constructor", "toString"]) {
      expect(isClientSupported(key)).toBe(false);
      expect(supportedTheme(key)).toBe("classic");
    }
  });
});
