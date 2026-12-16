import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keyboardReadingsOn, setKeyboardReadings, startFormReadings, startKeyboardReadings } from "./keyboard-readings";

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
    expect(document.querySelector("[data-text-samples]")).toBeNull();
  });

  describe("text sizes", () => {
    const widths = (asIs: number, refused: number) =>
      vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
        const adjust = this.parentElement?.style.getPropertyValue("-webkit-text-size-adjust");
        return new DOMRect(0, 0, adjust === "none" ? refused : asIs, 20);
      });
    const read = () => {
      vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
      setKeyboardReadings(true);
      const readings = startKeyboardReadings(parts())!;
      readings.update();
      const text = shown()!.textContent!;
      readings.stop();
      return text;
    };
    beforeEach(() => {
      vi.stubGlobal("DOMRect", class { constructor(public x: number, public y: number, public width: number, public height: number) {} });
      vi.stubGlobal("CSS", { supports: () => true, escape: (value: string) => value });
    });
    afterEach(() => {
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    });

    it("keeps what is measured apart from what is inferred", () => {
      widths(80, 80);
      const [measured, inferred] = read().split("INFERRED");
      expect(measured).toMatch(/^MEASURED/);
      expect(measured).toMatch(/pixel ratio \d/);
      expect(measured).toMatch(/field css/);
      expect(measured).not.toMatch(/enlarge/);
      expect(inferred).toMatch(/panel x1\.00 page x1\.00\nno enlargement seen/);
    });

    it("says so when the web view draws text larger than asked", () => {
      widths(100, 80);
      expect(read()).toMatch(/panel x1\.25 page x1\.25\nweb view seems to enlarge text/);
    });

    it("draws no conclusion where the adjustment cannot be refused", () => {
      vi.stubGlobal("CSS", { supports: () => false, escape: (value: string) => value });
      widths(100, 80);
      expect(read()).toMatch(/cannot tell here/);
    });
  });

  it("stores nothing but its own switch and sends nothing", () => {
    vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
    const send = vi.fn();
    vi.stubGlobal("fetch", send);
    setKeyboardReadings(true);
    const readings = startKeyboardReadings(parts())!;
    readings.update();
    readings.stop();
    expect(send).not.toHaveBeenCalled();
    expect(Object.keys(window.localStorage)).toEqual(["mykhaya.dev.keyboard-readings"]);
    vi.unstubAllGlobals();
  });

  describe("in a form sheet", () => {
    const frame = () => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve)));
    const sheetWith = (content: string) => {
      const sheet = document.createElement("div");
      sheet.innerHTML = `<h2 id="sheet-title">Private title</h2><div class="sheet-content">${content}</div>`;
      document.body.append(sheet);
      return sheet;
    };
    const FORM = '<div class="form-layout"><div class="form-field"><input value="Typed secret"></div><label class="member-row"><span class="member-row-name">Megan</span></label></div>';
    const readings = () => document.querySelector<HTMLElement>("[data-form-readings]");
    afterEach(() => document.body.replaceChildren());

    it("cannot be shown in a stable build, or before it is switched on", () => {
      const sheet = sheetWith(FORM);
      vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
      expect(startFormReadings(sheet)).toBeNull();
      setKeyboardReadings(true);
      vi.stubEnv("MYKHAYA_WEB_COMMIT", "");
      expect(startFormReadings(sheet)).toBeNull();
      expect(readings()).toBeNull();
      expect(document.querySelector("[data-text-samples], [data-compare-text]")).toBeNull();
    });

    it("shows sizes without any text from the form, and cleans up", async () => {
      vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
      setKeyboardReadings(true);
      const stop = startFormReadings(sheetWith(FORM))!;
      await frame();
      expect(readings()?.textContent).toMatch(/^MEASURED form[^]*\ntitle [^]*\ntext [^]*\nmember [^]*INFERRED/);
      expect(readings()?.textContent).not.toMatch(/Private|secret|Megan/);
      stop();
      expect(readings()).toBeNull();
      expect(document.querySelector("[data-text-samples]")).toBeNull();
    });

    it("compares text sizes only when asked, keeps the form as it was, and leaves nothing behind", async () => {
      vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
      setKeyboardReadings(true);
      const sheet = sheetWith(FORM);
      const input = sheet.querySelector("input")!;
      const set = vi.spyOn(sheet.style, "setProperty");
      const remove = vi.spyOn(sheet.style, "removeProperty");
      const button = () => document.querySelector<HTMLButtonElement>("[data-compare-text]");
      const stop = startFormReadings(sheet)!;
      await frame();
      expect(button()).toHaveAttribute("aria-pressed", "false");
      expect(set).not.toHaveBeenCalled();
      input.value = "Draft";
      button()!.click();
      await frame();
      expect(button()).toHaveAttribute("aria-pressed", "true");
      expect(set.mock.calls).toEqual([["-webkit-text-size-adjust", "100%"], ["text-size-adjust", "100%"]]);
      expect(sheet.querySelector("input")).toBe(input);
      expect(input.value).toBe("Draft");
      remove.mockClear();
      stop();
      expect(remove.mock.calls).toEqual([["-webkit-text-size-adjust"], ["text-size-adjust"]]);
      expect(button()).toBeNull();
      expect(Object.keys(window.localStorage)).toEqual(["mykhaya.dev.keyboard-readings"]);
    });

    it("waits for a form, such as Edit in an event's details", async () => {
      vi.stubEnv("MYKHAYA_WEB_COMMIT", "abc1234");
      setKeyboardReadings(true);
      const sheet = sheetWith("<p>Details</p>");
      const stop = startFormReadings(sheet)!;
      await frame();
      expect(readings()?.hidden).toBe(true);
      sheet.querySelector(".sheet-content")!.innerHTML = FORM;
      await frame();
      await frame();
      expect(readings()?.hidden).toBe(false);
      stop();
    });
  });
});
