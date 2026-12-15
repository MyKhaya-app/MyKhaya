import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keyboardReadingsOn, setKeyboardReadings, startKeyboardReadings } from "./keyboard-readings";

const parts = () => {
  const input = document.createElement("input");
  input.value = "Typed place";
  const panel = document.createElement("div");
  panel.textContent = "Suggested place";
  return { input, panel, body: null, sheet: null };
};
const shown = () => document.querySelector("[data-keyboard-readings]");

describe("keyboard readings", () => {
  beforeEach(() => window.localStorage.clear());
  afterEach(() => vi.unstubAllEnvs());

  it("cannot be shown in a stable build, even if it was switched on before", () => {
    vi.stubEnv("MYKHAYA_WEB_COMMIT", "");
    setKeyboardReadings(true);
    expect(keyboardReadingsOn()).toBe(false);
    expect(startKeyboardReadings(parts())).toBeNull();
    expect(shown()).toBeNull();
  });

  it("is off in a development build until switched on", () => {
    vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
    expect(startKeyboardReadings(parts())).toBeNull();
  });

  it("shows sizes without any text from the field or the results, and cleans up", () => {
    vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
    setKeyboardReadings(true);
    const readings = startKeyboardReadings(parts())!;
    readings.update();
    expect(shown()?.textContent).toContain("layout ");
    expect(shown()?.textContent).not.toMatch(/Typed|Suggested/);
    readings.stop();
    expect(shown()).toBeNull();
  });
});
