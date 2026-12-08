import { describe, expect, it } from "vitest";
import type { AppearanceThemeOption } from "@mykhaya/shared-types";
import { themeStatus } from "./theme-status";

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
