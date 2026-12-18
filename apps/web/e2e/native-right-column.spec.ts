import { expect, test, type Page } from "@playwright/test";
import { keyboard, mock } from "./support/calendar";

// The native right-hand column (app/styles.css, "Native right-hand column"):
// the page's tools (Calendar on the Duo's outer screen) or the
// notifications/profile pill at the top, the page actions (Back, Add) above
// the rail, and the rail at the bottom. These measure the real boxes of each
// on the real app, running as the native shell, and hold them clear of each
// other with the column's gap, on every screen that has the column and on the
// layouts that do not.
//
// The app runs as the native shell: Capacitor is given a native platform and
// a Keychain holding a synthetic token, and the page is opened on the DEV
// host because the native client only starts there. Every request to that
// host is answered here, from the local build or the Calendar mocks, so
// nothing reaches a server.

const HOST = "https://dev.mykhaya.app";
type Insets = { top?: number; right?: number; bottom?: number; left?: number };
type Screen = { name: string; width: number; height: number; insets: Insets; platform: "ios" | "android" | "web" };

// Safe areas as the responsive audit sets them (scripts/responsive-audit.mjs):
// the Duo's from ios-engineering-standards.md section 4.
const DUO = { top: 20, right: 93 };
const SCREENS: Screen[] = [
  { name: "duo-outer-512x740", width: 512, height: 740, insets: DUO, platform: "ios" },
  // The outer screen as the CSS describes it (678pt tall), and shorter still.
  { name: "duo-outer-512x678", width: 512, height: 678, insets: DUO, platform: "ios" },
  { name: "duo-outer-512x600", width: 512, height: 600, insets: DUO, platform: "ios" },
  { name: "duo-inner-900x740", width: 900, height: 740, insets: DUO, platform: "ios" },
  { name: "iphone-393x852", width: 393, height: 852, insets: { top: 59, bottom: 34 }, platform: "ios" },
  { name: "iphone-852x393-landscape", width: 852, height: 393, insets: { left: 59, right: 59, bottom: 21 }, platform: "ios" },
  { name: "ipad-768x1024", width: 768, height: 1024, insets: { top: 24, bottom: 20 }, platform: "ios" },
  { name: "ipad-1024x768", width: 1024, height: 768, insets: { top: 24, bottom: 20 }, platform: "ios" },
  { name: "android-phone-412x915", width: 412, height: 915, insets: { top: 24, bottom: 24 }, platform: "android" },
  { name: "android-compact-600x720", width: 600, height: 720, insets: { top: 24 }, platform: "android" },
  { name: "android-tablet-800x1280", width: 800, height: 1280, insets: { top: 24 }, platform: "android" },
  { name: "android-tablet-1280x800", width: 1280, height: 800, insets: { top: 24 }, platform: "android" },
  { name: "desktop-1280x800", width: 1280, height: 800, insets: {}, platform: "web" },
];

// Calendar registers Add; Routines & Reminders, a settings page, has Back on
// iOS and Add; Notifications settings has Back on iOS only; the Settings
// tab has neither.
function screenNamed(name: string): Screen {
  const screen = SCREENS.find((candidate) => candidate.name === name);
  if (!screen) throw new Error(`No screen ${name}`);
  return screen;
}

const PAGES = [
  // At 1280px in the browser Calendar's floating Add gives way to its toolbar
  // Add and the side panel (styles.css, "Desktop web").
  { name: "Calendar (Add)", path: "/calendar", actions: { ios: ["Add calendar event"], android: ["Add calendar event"], web: [] } },
  // The browser screen here is 1280px wide, where Nudges' floating Add gives
  // way to the header Add menu (styles.css, "Desktop web").
  { name: "Routines & Reminders (Back and Add)", path: "/settings/routines-reminders", actions: { ios: ["Back", "Add"], android: ["Add"], web: [] } },
  { name: "Notification settings (Back)", path: "/settings/notifications", actions: { ios: ["Back"], android: [], web: [] } },
  { name: "Settings (no actions)", path: "/settings", actions: { ios: [], android: [], web: [] } },
] as const;

const FEATURES = ["calendar", "location_search", "app_themes", "nudges"];
const GAP = 12; // --native-rail-gap

async function openAs(page: Page, screen: Screen, path: string, { theme = "classic", largeText = false } = {}) {
  await page.setViewportSize({ width: screen.width, height: screen.height });
  const safe = (side: keyof Insets) => `${screen.insets[side] ?? 0}px`;
  const css = `:root{--safe-top:${safe("top")} !important;--safe-right:${safe("right")} !important;--safe-bottom:${safe("bottom")} !important;--safe-left:${safe("left")} !important}${largeText ? "html{font-size:22.5px !important}" : ""}`;
  await page.addInitScript(({ platform, css }) => {
    // The document may not exist yet: the style goes into <head> as soon as
    // it does, before the app's first layout.
    const style = document.createElement("style");
    style.id = "test-safe-areas";
    style.textContent = css;
    const place = () => {
      if (!document.head) return false;
      document.head.append(style);
      return true;
    };
    if (!place()) {
      const observer = new MutationObserver(() => { if (place()) observer.disconnect(); });
      observer.observe(document, { childList: true, subtree: true });
    }
    if (platform === "web") return;
    const keychain: Record<string, string> = { "capacitor-storage_mykhaya.native.session.token": JSON.stringify("synthetic-test-token") };
    const methods = ["internalGetItem", "internalSetItem", "internalRemoveItem", "setSynchronizeKeychain", "clearItemsWithPrefix", "getPrefixedKeys"];
    const w = window as unknown as Record<string, unknown>;
    w.CapacitorCustomPlatform = { name: platform, plugins: {} };
    w.Capacitor = {
      PluginHeaders: [{ name: "SecureStorage", methods: methods.map((name) => ({ name, rtype: "promise" })) }],
      nativePromise: async (plugin: string, method: string, options: { prefixedKey?: string; data?: string }) => {
        if (plugin !== "SecureStorage") throw new Error(`${plugin} is not available in this test`);
        const key = options.prefixedKey ?? "";
        if (method === "internalGetItem") return { data: keychain[key] ?? null };
        if (method === "internalSetItem") { keychain[key] = options.data ?? ""; return {}; }
        if (method === "internalRemoveItem") { const had = key in keychain; delete keychain[key]; return { success: had }; }
        if (method === "getPrefixedKeys") return { keys: Object.keys(keychain) };
        return {};
      },
    };
  }, { platform: screen.platform, css });
  const local = test.info().project.use.baseURL ?? "http://localhost:8089";
  await page.route(`${HOST}/**`, async (route) => {
    const url = new URL(route.request().url());
    await route.fulfill({ response: await route.fetch({ url: local + url.pathname + url.search }) });
  });
  await mock(page, { theme, features: FEATURES });
  await page.goto(screen.platform === "web" ? path : HOST + path);
  await expect(page.locator(".app-shell nav[aria-label=\"Primary navigation\"]:visible").first()).toBeVisible();
  await expect(page.locator("#test-safe-areas")).toHaveCount(1);
  // The shell reads the right inset (the Duo's status column) on resize too.
  await page.evaluate(() => window.dispatchEvent(new Event("resize")));
}

type Box = { top: number; bottom: number; left: number; right: number };
type Column = {
  classes: string;
  width: number;
  height: number;
  upper: { name: string; box: Box; scrollable: boolean; clipped: boolean } | null;
  actions: { name: string; box: Box }[];
  rail: Box | null;
};

/** Every control in the right-hand column (or, without it, the floating
 *  actions and the bottom bar), measured. */
function measure(page: Page): Promise<Column> {
  return page.evaluate(() => {
    const box = (element: Element): Box => {
      const { top, bottom, left, right } = element.getBoundingClientRect();
      return { top, bottom, left, right };
    };
    const shown = (element: Element | null): element is HTMLElement => {
      if (!element) return false;
      const style = getComputedStyle(element);
      const { width, height } = element.getBoundingClientRect();
      return style.display !== "none" && style.visibility !== "hidden" && width > 0 && height > 0;
    };
    const shell = document.querySelector(".app-shell")!;
    // The upper group: Calendar's tools when they take the column, otherwise
    // the notifications/profile pill when it is in the column (fixed).
    const fixed = (element: Element | null) => shown(element) && getComputedStyle(element).position === "fixed" ? element : null;
    const tools = fixed(document.querySelector(".calendar-page .calendar-month-row-actions"));
    const pill = fixed(document.querySelector(".app-header-actions"));
    const upper = tools ?? pill;
    const rail = shell.querySelector(":scope > .bottom-nav");
    return {
      classes: shell.className,
      width: window.innerWidth,
      height: window.innerHeight,
      upper: upper && {
        name: tools ? "Calendar tools" : "notifications and profile",
        box: box(upper),
        scrollable: getComputedStyle(upper).overflowY === "auto" || getComputedStyle(upper).overflowY === "scroll",
        clipped: upper.scrollHeight > upper.clientHeight + 1,
      },
      actions: [...document.querySelectorAll(".consumer-action-dock > .consumer-action")]
        .filter(shown)
        .map((element) => ({ name: element.getAttribute("aria-label") ?? "", box: box(element) })),
      rail: shown(rail) ? box(rail) : null,
    };
  });
}

const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)) * Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));

/** One line per measurement, for the clearance figures in the report. */
function report(label: string, column: Column) {
  const round = (box: Box) => ({ top: Math.round(box.top * 10) / 10, bottom: Math.round(box.bottom * 10) / 10 });
  const above = column.actions.length && column.upper ? Math.min(...column.actions.map((action) => action.box.top)) - column.upper.box.bottom : null;
  const below = column.actions.length && column.rail ? column.rail.top - Math.max(...column.actions.map((action) => action.box.bottom)) : null;
  console.log(`MEASURE ${JSON.stringify({ label, rightColumn: column.classes.includes("native-right-column"), upper: column.upper && { ...round(column.upper.box), clipped: column.upper.clipped }, actions: column.actions.map((action) => ({ name: action.name, ...round(action.box), size: Math.round(action.box.bottom - action.box.top) })), rail: column.rail && round(column.rail), above: above === null ? null : Math.round(above * 10) / 10, below: below === null ? null : Math.round(below * 10) / 10 })}`);
}

function expectClear(column: Column, expected: readonly string[]) {
  const named: { name: string; box: Box }[] = [
    ...(column.upper ? [{ name: column.upper.name, box: column.upper.box }] : []),
    ...column.actions,
    ...(column.rail ? [{ name: "navigation rail", box: column.rail }] : []),
  ];
  const problems: string[] = [];
  named.forEach((control, index) => {
    for (const other of named.slice(index + 1)) {
      const area = overlap(control.box, other.box);
      if (area > 0.5) problems.push(`${control.name} overlaps ${other.name} by ${area.toFixed(1)}px²`);
    }
    const { box } = control;
    if (box.top < -0.5 || box.left < -0.5 || box.bottom > column.height + 0.5 || box.right > column.width + 0.5) {
      problems.push(`${control.name} is not wholly on screen`);
    }
  });
  expect(problems).toEqual([]);
  expect(column.actions.map((action) => action.name)).toEqual(expected.map((name) => (name === "Add" ? expect.stringContaining("Add") : name)));

  const rightColumn = column.classes.includes("native-right-column");
  for (const action of column.actions) {
    const size = Math.min(action.box.bottom - action.box.top, action.box.right - action.box.left);
    // The rail's controls are 40px; elsewhere the floating row's 52px.
    expect(size, `${action.name} touch target`).toBeGreaterThanOrEqual(rightColumn ? 40 - 0.5 : 44);
  }
  if (!rightColumn || !column.rail) return;

  // The column's gap below the actions (above the rail) and above them (below
  // the upper group).
  const stack = column.actions.map((action) => action.box);
  if (stack.length) {
    const lowest = Math.max(...stack.map((box) => box.bottom));
    const highest = Math.min(...stack.map((box) => box.top));
    expect(column.rail.top - lowest, "gap above the rail").toBeGreaterThanOrEqual(GAP - 0.5);
    if (column.upper) expect(highest - column.upper.box.bottom, "gap below the upper group").toBeGreaterThanOrEqual(GAP - 0.5);
  } else if (column.upper) {
    expect(column.rail.top - column.upper.box.bottom, "gap above the rail").toBeGreaterThanOrEqual(GAP - 0.5);
  }
  // Every control sits on the rail's centre line.
  const centre = (box: Box) => (box.left + box.right) / 2;
  for (const action of column.actions) expect(Math.abs(centre(action.box) - centre(column.rail)), `${action.name} centred on the rail`).toBeLessThanOrEqual(1);
  // A squeezed upper group scrolls rather than hiding its tools.
  if (column.upper?.clipped) expect(column.upper.scrollable, `${column.upper.name} scrolls when squeezed`).toBe(true);
}

async function settled(page: Page, expected: readonly string[]) {
  // The actions on screen: a page may keep one in the DOM but not show it
  // (Nudges' Add from 1280px in the browser).
  const shown = page.locator(".consumer-action-dock > .consumer-action:visible");
  if (expected.length) await expect(shown).toHaveCount(expected.length);
  else await expect(shown).toHaveCount(0);
  // Let the rail's measured height reach the column's variables.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

const shot = (page: Page, name: string) =>
  page.screenshot({ path: `test-results/native-right-column/${name}-${test.info().project.name}.png`.replaceAll(/[ ,()&]+/g, "-") });

// The page may still be prefetching through openAs's forwarding route when a
// test ends; that request outlives the page and is of no interest.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

test.describe("the native right-hand column keeps its controls clear of each other", () => {
  test.skip(({ browserName }) => browserName !== "chromium", "Layout is measured once, in Chromium; the shell's other browsers run the sheet and form specs.");

  for (const screen of SCREENS) {
    for (const target of PAGES) {
      test(`${screen.name}, ${target.name}`, async ({ page }) => {
        const expected = target.actions[screen.platform];
        await openAs(page, screen, target.path);
        await settled(page, expected);
        await shot(page, `${screen.name}-${target.name}`);
        { const column = await measure(page); report(test.info().title, column); expectClear(column, expected); }
      });
    }
  }

  for (const theme of ["classic", "christmas"]) {
    for (const screen of SCREENS.filter((candidate) => candidate.name.startsWith("duo") || candidate.name.startsWith("ipad"))) {
      for (const target of PAGES.slice(0, 2)) {
        test(`${screen.name}, ${target.name}, enlarged text, ${theme}`, async ({ page }) => {
          const expected = target.actions[screen.platform];
          await openAs(page, screen, target.path, { theme, largeText: true });
          await settled(page, expected);
          await shot(page, `${screen.name}-${target.name}-large-${theme}`);
          { const column = await measure(page); report(test.info().title, column); expectClear(column, expected); }
        });
      }
    }
  }

  // Folding, unfolding and rotating re-lay the column without a reload.
  const CHANGES: [string, Screen, Screen][] = [
    ["unfolding and folding the Duo", screenNamed("duo-outer-512x740"), screenNamed("duo-inner-900x740")],
    ["rotating an iPad", screenNamed("ipad-768x1024"), screenNamed("ipad-1024x768")],
    ["rotating an iPhone", screenNamed("iphone-393x852"), screenNamed("iphone-852x393-landscape")],
  ];
  for (const [change, from, to] of CHANGES) {
    for (const target of PAGES.slice(0, 2)) {
      test(`${change}, ${target.name}`, async ({ page }) => {
        const expected = target.actions[from.platform];
        await openAs(page, from, target.path);
        await settled(page, expected);
        { const column = await measure(page); report(test.info().title, column); expectClear(column, expected); }
        for (const screen of [to, from]) {
          await page.setViewportSize({ width: screen.width, height: screen.height });
          await page.evaluate(({ insets }) => {
            const safe = (side: string) => `${insets[side] ?? 0}px`;
            document.getElementById("test-safe-areas")!.textContent = `:root{--safe-top:${safe("top")} !important;--safe-right:${safe("right")} !important;--safe-bottom:${safe("bottom")} !important;--safe-left:${safe("left")} !important}`;
            window.dispatchEvent(new Event("resize"));
          }, { insets: screen.insets as Record<string, number> });
          await settled(page, expected);
          await shot(page, `${change}-${target.name}-${screen.name}`);
          { const column = await measure(page); report(test.info().title, column); expectClear(column, expected); }
        }
      });
    }
  }

  // With the keyboard open the shell takes the rail away and keeps the page
  // actions; the upper group still stops the column's gap above them. Closing
  // it brings the rail back with every gap kept.
  const KEYBOARD: [string, string][] = [
    ["duo-outer-512x678", "/calendar"],
    ["duo-outer-512x678", "/settings/routines-reminders"],
    ["duo-inner-900x740", "/settings/routines-reminders"],
    ["ipad-1024x768", "/settings/routines-reminders"],
  ];
  for (const [name, path] of KEYBOARD) {
    test(`${name}, ${path}, keyboard opened and closed`, async ({ page }) => {
      const screen = screenNamed(name);
      const target = PAGES.find((candidate) => candidate.path === path)!;
      const expected = target.actions[screen.platform];
      await openAs(page, screen, path);
      await settled(page, expected);
      await keyboard(page, 255);
      await expect(page.locator(".app-shell.native-keyboard-open")).toHaveCount(1);
      await expect(page.locator(".app-shell > .bottom-nav")).toHaveCount(0);
      await settled(page, expected);
      const open = await measure(page);
      report(`${test.info().title}: open`, open);
      expectClear(open, expected);
      if (open.upper && open.actions.length) {
        const highest = Math.min(...open.actions.map((action) => action.box.top));
        expect(highest - open.upper.box.bottom, "gap below the upper group, keyboard open").toBeGreaterThanOrEqual(GAP - 0.5);
      }
      await keyboard(page, 0);
      await expect(page.locator(".app-shell.native-keyboard-open")).toHaveCount(0);
      await expect(page.locator(".app-shell > .bottom-nav")).toHaveCount(1);
      await settled(page, expected);
      const closed = await measure(page);
      report(`${test.info().title}: closed`, closed);
      expectClear(closed, expected);
    });
  }

  // An action that comes and goes on the same page (Routines & Reminders
  // withdraws Add while its form is open) re-lays the column.
  test("Duo outer, Add withdrawn and restored on the same page", async ({ page }) => {
    await openAs(page, screenNamed("duo-outer-512x678"), "/settings/routines-reminders");
    const check = async (expected: string[], label: string) => {
      await settled(page, expected);
      const column = await measure(page);
      report(`Duo outer 512x678, Routines & Reminders, ${label}`, column);
      expectClear(column, expected);
    };
    await check(["Back", "Add"], "Back and Add");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await page.getByRole("dialog", { name: "Add" }).getByRole("button", { name: "New Reminder" }).click();
    // The form is open: the page withdraws Add.
    await check(["Back"], "form open, Back only");
    await page.getByRole("button", { name: "Cancel" }).first().click();
    await check(["Back", "Add"], "form closed, Add restored");
  });
});
