import { describe, expect, it } from "vitest";
import type { AppearanceThemeOption } from "@mykhaya/shared-types";
import { automaticActivationNote, showingNowSubtitle, themeStatus } from "./theme-status";

const CHRISTMAS: AppearanceThemeOption = {
  key: "christmas",
  name: "Christmas",
  seasonal: true,
  available: true,
  available_until: "2027-01-01T00:00:00Z",
  locked: false,
  availability_reason: "available",
};
const CLASSIC: AppearanceThemeOption = {
  key: "classic",
  name: "Classic MyKhaya",
  seasonal: false,
  available: true,
  available_until: null,
  locked: false,
};
const BASE = { seasonalThemesEnabled: false, selectedTheme: null, entitled: true, timezone: "Europe/London" } as const;

describe("themeStatus under automatic activation", () => {
  it("shows Christmas as on for this season, with Classic still choosable", () => {
    const context = { ...BASE, effectiveTheme: "christmas" as const };
    expect(themeStatus(CHRISTMAS, context)).toMatchObject({ situation: "in_use", label: "On for this season" });
    expect(themeStatus(CLASSIC, context)).toMatchObject({ situation: "selectable", canSelect: true });
  });

  it("after returning to Classic: Classic in use, Christmas chosen again through the existing switch", () => {
    const context = { ...BASE, effectiveTheme: "classic" as const };
    expect(themeStatus(CLASSIC, context)).toMatchObject({ situation: "in_use" });
    expect(themeStatus(CHRISTMAS, context)).toMatchObject({ situation: "seasonal_off", canSelect: false });
    expect(themeStatus(CHRISTMAS, { ...context, seasonalThemesEnabled: true })).toMatchObject({
      situation: "selectable",
      canSelect: true,
    });
  });

  it("an explicit choice is still reported as 'In use'", () => {
    const context = { ...BASE, seasonalThemesEnabled: true, selectedTheme: "christmas" as const, effectiveTheme: "christmas" as const };
    expect(themeStatus(CHRISTMAS, context)).toMatchObject({ situation: "in_use", label: "In use" });
  });
});

describe("Showing now wording", () => {
  it("a standard theme is described as the person's standard theme", () => {
    expect(showingNowSubtitle(CLASSIC, "Europe/London")).toBe("Your standard theme.");
    expect(showingNowSubtitle(undefined, "Europe/London")).toBe("Your standard theme.");
  });

  it("a seasonal theme ends on the last inclusive day of the server's window, in the person's timezone", () => {
    expect(showingNowSubtitle(CHRISTMAS, "Europe/London")).toBe(
      "Seasonal, until 31 December. Then back to Classic MyKhaya.",
    );
    // Midnight local in Auckland is still 31 December there.
    expect(showingNowSubtitle({ ...CHRISTMAS, available_until: "2026-12-31T11:00:00Z" }, "Pacific/Auckland")).toBe(
      "Seasonal, until 31 December. Then back to Classic MyKhaya.",
    );
  });

  it("without a known end, never guesses one", () => {
    expect(showingNowSubtitle({ ...CHRISTMAS, available_until: null }, "Europe/London")).toBe(
      "Seasonal. Then back to Classic MyKhaya.",
    );
  });

  it("the automatic-activation note names the return action and the season-long effect", () => {
    expect(automaticActivationNote("Christmas")).toBe(
      "MyKhaya has switched Christmas on for this season. Choose “Show my standard theme instead” " +
        "if you'd prefer your standard look; Christmas then stays off for the rest of the season.",
    );
  });
});
