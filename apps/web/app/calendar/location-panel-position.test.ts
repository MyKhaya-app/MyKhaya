import { Capacitor } from "@capacitor/core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { choosePlacement, COMFORTABLE_HEIGHT, isCramped, isMobileLayout, MAX_PANEL_HEIGHT, roomAround, scrollForRoom, scrollForRoomAbove, trustedRegion } from "./location-panel-position";

// Where the Calendar location suggestions open (location-services.md §21.18).
const input = (top: number) => ({ top, bottom: top + 48 });

describe("choosePlacement", () => {
  it("opens below when there is comfortable room, even with more above", () => {
    expect(choosePlacement({ top: 0, bottom: 1000 }, input(600))).toEqual({ placement: "below", maxHeight: 340 });
  });

  it("opens above when there is too little below and more above", () => {
    expect(choosePlacement({ top: 80, bottom: 340 }, input(280))).toEqual({ placement: "above", maxHeight: 188 });
  });

  it("stays below when below is tight but still the larger side", () => {
    expect(choosePlacement({ top: 80, bottom: 340 }, input(90)).placement).toBe("below");
  });

  it("never exceeds the room there is, the maximum, or zero", () => {
    expect(choosePlacement({ top: 0, bottom: 2000 }, input(10)).maxHeight).toBe(MAX_PANEL_HEIGHT);
    expect(choosePlacement({ top: 0, bottom: 40 }, input(0)).maxHeight).toBe(0);
  });
});

describe("isCramped (the landscape exception)", () => {
  const HEADER_AND_FOOTER = 135;

  it("applies to a phone in landscape with its keyboard open", () => {
    expect(isCramped({ width: 667, height: 375, visibleHeight: 169 }, HEADER_AND_FOOTER)).toBe(true);
  });

  it("does not apply in landscape once the keyboard closes", () => {
    expect(isCramped({ width: 667, height: 375, visibleHeight: 375 }, HEADER_AND_FOOTER)).toBe(false);
  });

  it("never applies in portrait, however little room there is", () => {
    expect(isCramped({ width: 320, height: 568, visibleHeight: 315 }, HEADER_AND_FOOTER)).toBe(false);
    expect(isCramped({ width: 320, height: 568, visibleHeight: 150 }, HEADER_AND_FOOTER)).toBe(false);
  });

  it("does not apply to the Duo's inner screen, a tablet or a desktop with room", () => {
    expect(isCramped({ width: 900, height: 740, visibleHeight: 410 }, HEADER_AND_FOOTER)).toBe(false);
    expect(isCramped({ width: 1440, height: 900, visibleHeight: 900 }, HEADER_AND_FOOTER)).toBe(false);
  });
});

describe("scrollForRoom", () => {
  const after = (region: { top: number; bottom: number }, top: number, scrollTop: number, max: number) => {
    const delta = scrollForRoom(region, input(top), scrollTop, max);
    expect(scrollTop + delta).toBeGreaterThanOrEqual(0);
    expect(scrollTop + delta).toBeLessThanOrEqual(max);
    return { delta, field: input(top - delta) };
  };

  it("does not scroll when the input is visible with a comfortable side", () => {
    expect(scrollForRoom({ top: 0, bottom: 800 }, input(100), 50, 500)).toBe(0);
    expect(scrollForRoom({ top: 0, bottom: 800 }, input(700), 50, 500)).toBe(0);
  });

  it("makes room in a short sheet body, keeping the whole input visible", () => {
    const region = { top: 80, bottom: 340 };
    const { field } = after(region, 190, 300, 600);
    const { above, below } = roomAround(region, field);
    expect(Math.max(above, below)).toBeGreaterThanOrEqual(190);
    expect(field.top).toBeGreaterThanOrEqual(region.top);
    expect(field.bottom).toBeLessThanOrEqual(region.bottom);
  });

  it("uses the other direction when the sheet cannot scroll any further down", () => {
    const region = { top: 80, bottom: 340 };
    const { delta, field } = after(region, 190, 600, 600);
    expect(delta).toBeLessThan(0);
    expect(choosePlacement(region, field).placement).toBe("above");
  });

  it("brings back an input hidden behind the keyboard or under the header", () => {
    const region = { top: 80, bottom: 700 };
    expect(after(region, 900, 100, 900).field.bottom).toBeLessThanOrEqual(region.bottom);
    expect(after(region, 20, 500, 900).field.top).toBeGreaterThanOrEqual(region.top);
  });

  it("aims for no more than a comfortable height", () => {
    const region = { top: 0, bottom: 1000 };
    const { field } = after(region, 960, 0, 2000);
    expect(roomAround(region, field).above).toBeGreaterThanOrEqual(COMFORTABLE_HEIGHT);
  });
});

// Both physical-device failures (§21.19, §21.20): the panel opened downwards,
// behind the keyboard, with room above the field.
describe("upwards first, on a mobile layout", () => {
  const sheetBody = { top: 137, bottom: 771 };

  it("opens above although below measures as larger or comfortable", () => {
    expect(choosePlacement(sheetBody, input(290)).placement).toBe("below");
    expect(choosePlacement(sheetBody, input(290), true)).toEqual({ placement: "above", maxHeight: 141 });
  });

  it("opens below only when no suggestion fits above", () => {
    expect(choosePlacement(sheetBody, input(150), true).placement).toBe("below");
  });

  it("prefers above when neither side has room for a suggestion", () => {
    expect(choosePlacement({ top: 100, bottom: 290 }, input(180), true).placement).toBe("above");
  });

  it("counts nothing in the lower half of the screen as usable while no keyboard is reported", () => {
    expect(trustedRegion(sheetBody, sheetBody, input(290), false, 852)).toEqual({ top: 137, bottom: 426 });
    expect(trustedRegion({ top: 137, bottom: 420 }, sheetBody, input(290), true, 852).bottom).toBe(420);
  });

  it("ignores a page offset that contradicts the visible input", () => {
    const seen = { top: 279, bottom: 771 };
    expect(choosePlacement(seen, input(340), true).placement).toBe("below");
    const region = trustedRegion(seen, sheetBody, input(340), false, 852);
    expect(choosePlacement(region, input(340), true)).toEqual({ placement: "above", maxHeight: 191 });
  });

  it("keeps a page offset that leaves room for a suggestion", () => {
    expect(trustedRegion({ top: 200, bottom: 771 }, sheetBody, input(340), false, 852).top).toBe(200);
  });

  it("scrolls for as much room above as the keyboard leaves", () => {
    const region = { top: 80, bottom: 380 };
    const delta = scrollForRoomAbove(region, input(90), 300, 600);
    expect(roomAround(region, input(90 - delta)).above).toBe(234);
    expect(input(90 - delta).bottom).toBeLessThanOrEqual(region.bottom);
  });

  it("does not move the input into the half of the screen a keyboard might cover", () => {
    const region = { top: 137, bottom: 426 };
    const delta = scrollForRoomAbove(region, input(150), 300, 600, sheetBody.bottom);
    expect(input(150 - delta).bottom).toBe(420);
    // Already lower, because the device put it there: left alone.
    expect(scrollForRoomAbove(region, input(480), 300, 600, sheetBody.bottom)).toBe(0);
  });
});

describe("isMobileLayout", () => {
  const given = (width: number, coarse: boolean, native = false) => {
    vi.stubGlobal("innerWidth", width);
    vi.stubGlobal("matchMedia", () => ({ matches: coarse }));
    vi.spyOn(Capacitor, "isNativePlatform").mockReturnValue(native);
    return isMobileLayout();
  };
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("needs only one of: a phone-width page, a touch screen, the native app", () => {
    expect(given(393, false)).toBe(true);
    expect(given(900, true)).toBe(true);
    expect(given(900, false, true)).toBe(true);
  });

  it("is not a desktop window", () => {
    expect(given(1440, false)).toBe(false);
  });
});
