// Rendered-geometry harness for the shared form layout and bottom sheet.
//
// Bundles scripts/form-layout-fixtures.tsx (real components), loads it with
// the real design tokens and app/styles.css in Chromium, drives each fixture
// into its interactive states (extra destination rows, validation messages,
// a keyboard-reduced viewport) and measures every state with
// scripts/layout-inspector.mjs across phone, Duo-class, tablet and desktop
// viewports. Needs no running stack and no account.
//
// Usage: pnpm --filter @mykhaya/web test:layout [-- --out <dir>] [--styles <file>]
// --styles measures an alternative stylesheet in place of app/styles.css, for
// proving the harness fails when a defect is reintroduced.
// Exits 1 if any state has a layout or functional failure.
//
// Safe areas cannot be produced by Chromium (env() is always 0), so profiles
// set the shared --safe-* custom properties directly. The iPhone Duo values
// are the physical measurements recorded in
// docs/engineering/ios-engineering-standards.md §4 (right inset ~93pt,
// status column ~165pt folded / ~106pt unfolded). The Duo viewport sizes are
// representative of the native-layout class ranges, not measured devices.
// None of this replaces physical-device review.

import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "esbuild";
import { chromium } from "@playwright/test";
import { inspectLayoutInPage, INTENDED_HORIZONTAL_SCROLLERS } from "./layout-inspector.mjs";

const webDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outArg = process.argv.indexOf("--out");
const outputDir = path.resolve(
  outArg > -1 ? process.argv[outArg + 1] : path.join(webDir, "test-results", "form-layout-harness", new Date().toISOString().replace(/[:.]/g, "-")),
);

const iphoneHome = { top: 20, bottom: 0 };
const iphoneNotch = { top: 59, bottom: 34 };
const notchLandscape = { left: 59, right: 59, bottom: 21 };
// `only` limits a profile to one fixture. A phone in landscape with its
// keyboard open leaves the shared sheet no usable body, for every form: a
// known limitation of BottomSheet, recorded in location-services.md §21.18.
// The location panel handles that case itself, so it is measured there.
export const PROFILES = [
  { name: "320x568", width: 320, height: 568, insets: iphoneHome },
  { name: "375x667", width: 375, height: 667, insets: iphoneHome },
  { name: "393x852", width: 393, height: 852, insets: iphoneNotch },
  { name: "430x932", width: 430, height: 932, insets: iphoneNotch },
  { name: "667x375-landscape", width: 667, height: 375, insets: {} },
  { name: "852x393-landscape-notch", width: 852, height: 393, insets: notchLandscape },
  { name: "duo-outer-450x720", width: 450, height: 720, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 165 } },
  { name: "duo-outer-512x740", width: 512, height: 740, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 165 } },
  { name: "duo-inner-900x740", width: 900, height: 740, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 106 } },
  { name: "768x1024", width: 768, height: 1024, insets: {} },
  { name: "1024x768", width: 1024, height: 768, insets: {} },
  { name: "1280x800", width: 1280, height: 800, insets: {} },
  { name: "1440x900", width: 1440, height: 900, insets: {} },
  { name: "393x852-keyboard", width: 393, height: 852, insets: iphoneNotch, keyboard: 336 },
  { name: "320x568-keyboard", width: 320, height: 568, insets: iphoneHome, keyboard: 253 },
  { name: "667x375-landscape-keyboard", width: 667, height: 375, insets: {}, keyboard: 206, only: "event-editor-location" },
  { name: "852x393-landscape-notch-keyboard", width: 852, height: 393, insets: notchLandscape, keyboard: 220, only: "event-editor-location" },
  { name: "duo-inner-900x740-keyboard", width: 900, height: 740, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 106 }, keyboard: 330 },
  { name: "duo-outer-512x740-keyboard", width: 512, height: 740, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 165 }, keyboard: 300 },
];

async function bundle() {
  await fs.mkdir(outputDir, { recursive: true });
  await build({
    entryPoints: [path.join(webDir, "scripts", "form-layout-fixtures.tsx")],
    bundle: true,
    format: "iife",
    platform: "browser",
    jsx: "automatic",
    outfile: path.join(outputDir, "fixtures.js"),
    alias: { "@": webDir },
    // No web commit, as in a stable build: development-only readings stay off.
    define: { "process.env.NODE_ENV": '"production"', "process.env.MYKHAYA_WEB_COMMIT": '""', "process.env.MYKHAYA_WEB_BUILD_TIME": '""' },
    logLevel: "warning",
  });
  const tokens = await fs.readFile(path.resolve(webDir, "..", "..", "packages", "design-tokens", "src", "tokens.css"), "utf8");
  const stylesArg = process.argv.indexOf("--styles");
  const styles = await fs.readFile(stylesArg > -1 ? path.resolve(process.argv[stylesArg + 1]) : path.join(webDir, "app", "styles.css"), "utf8");
  const html = `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><style>${tokens}</style><style>${styles}</style><style id="insets"></style></head><body><div id="root"></div><script src="fixtures.js"></script></body></html>`;
  const page = path.join(outputDir, "fixtures.html");
  await fs.writeFile(page, html, "utf8");
  return pathToFileURL(page).href;
}

function insetCss(insets) {
  const value = (side) => `${insets[side] ?? 0}px`;
  return `:root{--safe-top:${value("top")};--safe-right:${value("right")};--safe-bottom:${value("bottom")};--safe-left:${value("left")};}`;
}

async function inspect(page, profile, extra = {}) {
  return page.evaluate(inspectLayoutInPage, {
    rootSelector: ".bottom-sheet",
    checkReachability: true,
    overlay: profile.overlay ?? null,
    intendedScrollers: INTENDED_HORIZONTAL_SCROLLERS,
    visibleHeight: profile.keyboard ? profile.height - profile.keyboard : null,
    ...extra,
  });
}

// Each scenario returns the states to measure; `checks` are functional
// assertions about the interactive state itself.
const SCENARIOS = [
  {
    // Location Services (§21.18): the suggestion panel part-way down the
    // event editor, with the on-screen keyboard opening before anything is
    // typed, as on a phone. Opens upwards or downwards by the room there is.
    fixture: "event-editor-location",
    async run(page, measure, profile) {
      const sheet = page.locator(".bottom-sheet");
      const input = sheet.getByRole("combobox", { name: "Location" });
      const panel = sheet.locator(".location-field-search");
      const body = sheet.locator(".sheet-content");
      const seen = () => page.evaluate(() => [...document.querySelectorAll(".location-field-search [role=option]")].filter((option) => {
        const box = option.getBoundingClientRect();
        const bottom = Math.min(box.bottom, window.visualViewport.height);
        const hit = document.elementFromPoint(box.left + box.width / 2, box.top + 22);
        return bottom - box.top >= 44 && hit && option.contains(hit);
      }).length);
      const summaryTop = () => body.evaluate((element) => element.querySelector("details").getBoundingClientRect().top - element.getBoundingClientRect().top + element.scrollTop);
      const restingTop = await summaryTop();
      await input.click();
      if (profile.keyboard) await page.evaluate((height) => window.simulateKeyboard(height), profile.keyboard);
      const checks = [];
      await panel.getByText(/private place search/).waitFor({ timeout: 5000 }).catch(() => checks.push("Privacy note not shown before typing"));
      if (await page.evaluate(() => window.locationSearches)) checks.push("Searched before anything was typed");
      await measure("focused", checks);

      const openChecks = [];
      await input.fill("rive");
      await panel.getByRole("group", { name: "Suggested places" }).waitFor({ state: "attached", timeout: 5000 }).catch(() => openChecks.push("Suggested places not shown"));
      if ((await seen()) < 1) openChecks.push("No suggestion can be seen and tapped");
      if (profile.keyboard && (await panel.getAttribute("data-placement")) !== "above") openChecks.push("Did not open upwards with the keyboard open");
      if (Math.abs((await summaryTop()) - restingTop) > 1) openChecks.push("The panel moved the rest of the form");
      const searches = await page.evaluate(() => window.locationSearches);
      await measure("typed", openChecks);

      // Both directions, by scrolling the real sheet: input at the bottom of
      // the body, then (with space added after the form) at the top.
      const moveChecks = [];
      const inputTo = (edge) => body.evaluate((element, where) => {
        const field = element.querySelector(".location-field-input").getBoundingClientRect();
        const view = element.getBoundingClientRect();
        element.scrollTop += where === "bottom" ? field.bottom - view.bottom + 8 : field.top - view.top - 8;
      }, edge);
      await body.evaluate((element) => { element.firstElementChild.style.marginBottom = "900px"; });
      await inputTo("bottom");
      await page.waitForTimeout(60);
      if ((await panel.getAttribute("data-placement")) !== "above") moveChecks.push("Did not open upwards with the input at the bottom");
      await measure("opens-up", moveChecks);
      // As the person's own scroll: otherwise a mobile layout makes room above again.
      await body.dispatchEvent("wheel");
      await inputTo("top");
      await page.waitForTimeout(60);
      const downChecks = [];
      if ((await panel.getAttribute("data-placement")) !== "below") downChecks.push("Did not open downwards with the input at the top");
      // The results scroll on their own: neither the sheet nor the choice moves.
      const before = await body.evaluate((element) => element.scrollTop);
      await panel.evaluate((element) => { element.scrollTop = element.scrollHeight; });
      if (!(await panel.evaluate((element) => element.scrollTop > 0))) downChecks.push("Results do not scroll");
      if ((await body.evaluate((element) => element.scrollTop)) !== before) downChecks.push("Scrolling the results scrolled the sheet");
      if ((await input.inputValue()) !== "rive") downChecks.push("Scrolling the results chose a location");
      if ((await page.evaluate(() => window.locationSearches)) !== searches) downChecks.push("Moving the panel sent another search");
      await measure("opens-down", downChecks);

      const closeChecks = [];
      await panel.evaluate((element) => { element.scrollTop = 0; });
      await panel.getByRole("option").first().click();
      if (await panel.count()) closeChecks.push("Choosing did not close the panel");
      if (!(await input.inputValue()).startsWith("Grandma")) closeChecks.push("Choosing did not fill the field");
      if (await sheet.getAttribute("data-location-panel")) closeChecks.push("The sheet's header and footer did not come back");
      if (profile.keyboard) await page.evaluate(() => window.simulateKeyboard(0));
      if (!(await sheet.getByRole("button", { name: "Save event" }).isVisible())) closeChecks.push("Save is not visible after choosing");
      if (closeChecks.length) await measure("chosen", closeChecks);
    },
  },
  {
    // Location Services B.1 (§21.7): the open list with long previous
    // locations and places, the search-country line and the actions.
    fixture: "location-suggestions",
    async run(page, measure) {
      const sheet = page.locator(".bottom-sheet");
      const input = sheet.getByRole("combobox", { name: "Location" });
      await input.click();
      await input.fill("rive");
      const checks = [];
      await sheet.getByRole("group", { name: "Suggested places" }).waitFor({ timeout: 5000 }).catch(() => checks.push("Suggested places not shown"));
      if (!(await sheet.getByText(/^Previously used/).first().isVisible())) checks.push("Previously used group not shown");
      const options = sheet.getByRole("option");
      for (let index = 0; index < (await options.count()); index += 1) {
        const box = await options.nth(index).boundingBox();
        if (!box || box.height < 44) checks.push(`Option ${index + 1} is not a 44px target`);
      }
      for (const name of ["Show more places", "Change", "Type without suggestions"]) {
        const box = await sheet.getByRole("button", { name, exact: true }).boundingBox();
        if (!box || box.height < 44) checks.push(`${name} is not a 44px target`);
      }
      if (!(await sheet.getByText(/Searching in Saint Helena/).isVisible())) checks.push("Search country not shown");
      await measure("suggestions-open", checks, { scrollToEnd: true });
    },
  },
  {
    // Personal Country or region (Location Services §21.15): the longest
    // country name chosen, then the searchable list open.
    fixture: "country-picker",
    async run(page, measure) {
      const sheet = page.locator(".bottom-sheet");
      const input = sheet.getByRole("combobox", { name: "Country or region" });
      const checks = [];
      if ((await input.inputValue()) !== "Saint Helena, Ascension and Tristan da Cunha") checks.push("Chosen country not shown");
      await measure("chosen-long-name", checks);
      await input.click();
      await input.fill("sa");
      const listChecks = [];
      const options = sheet.getByRole("option");
      if ((await options.count()) < 3) listChecks.push("Expected several matching options");
      for (let index = 0; index < Math.min(await options.count(), 4); index += 1) {
        const box = await options.nth(index).boundingBox();
        if (!box || box.height < 44) listChecks.push(`Option ${index + 1} is not a 44px target`);
      }
      await measure("list-open", listChecks);
    },
  },
  {
    // Location Services Release B: the location field with a chosen place,
    // then in search mode (no server here, so the "unavailable" state).
    fixture: "location-field",
    async run(page, measure) {
      const sheet = page.locator(".bottom-sheet");
      const checks = [];
      if (!(await sheet.getByText("Place: Riverside", { exact: false }).isVisible())) checks.push("Chosen place card not shown");
      for (const name of ["Change", /Remove place/, "Use the series location"]) {
        const button = sheet.getByRole("button", { name, exact: typeof name === "string" });
        const box = await button.boundingBox();
        if (!box || box.height < 44) checks.push(`${name} is not a 44px target`);
      }
      await measure("chosen-place", checks);
      await sheet.getByRole("button", { name: "Change", exact: true }).click();
      const searchChecks = [];
      if (!(await sheet.getByRole("combobox").count())) searchChecks.push("Search mode did not make the field a combobox");
      await sheet.getByText("Place search isn't available right now", { exact: false }).waitFor({ timeout: 5000 }).catch(() => searchChecks.push("Unavailable message not shown"));
      await measure("search-unavailable", searchChecks);
    },
  },
  {
    fixture: "event-map-place",
    async run(page, measure) {
      const sheet = page.locator(".bottom-sheet");
      const checks = [];
      const links = sheet.locator("a.event-view-map-link");
      if (await links.count() !== 2) checks.push("Expected two map links");
      const apple = await links.nth(0).getAttribute("href");
      if (!apple || !new URL(apple).searchParams.get("ll")) checks.push("Apple Maps link does not use the place coordinates");
      if (!(await sheet.getByRole("link", { name: "© OpenStreetMap contributors" }).isVisible())) checks.push("Data credit not visible");
      await measure("chosen-place", checks, { scrollToEnd: true });
    },
  },
  {
    // Location Services Release A: map links in the event view. Geometry is
    // measured by the inspector; these checks cover the links themselves.
    fixture: "event-map-links",
    async run(page, measure) {
      const sheet = page.locator(".bottom-sheet");
      const checks = [];
      const links = sheet.locator("a.event-view-map-link");
      if (await links.count() !== 2) checks.push("Expected Apple Maps and Google Maps links");
      for (const [index, host] of [[0, "maps.apple.com"], [1, "www.google.com"]]) {
        const link = links.nth(index);
        const href = await link.getAttribute("href");
        if (!href || new URL(href).host !== host || !href.startsWith("https://")) checks.push(`Link ${index + 1} is not a fixed HTTPS ${host} URL`);
        if (await link.getAttribute("target") !== "_blank") checks.push(`Link ${index + 1} does not open outside the page`);
        const box = await link.boundingBox();
        if (!box || box.height < 44 || box.width < 44) checks.push(`Link ${index + 1} is smaller than 44x44`);
        await link.focus();
        if (!(await link.evaluate((element) => element === document.activeElement))) checks.push(`Link ${index + 1} is not keyboard reachable`);
      }
      if (!(await sheet.getByText("isn't a verified address", { exact: false }).isVisible())) checks.push("Unverified-location hint is not visible");
      await measure("long-location", checks, { scrollToEnd: true });
    },
  },
  {
    fixture: "copy-event",
    async run(page, measure) {
      const sheet = page.locator(".bottom-sheet");
      const checks = [];
      const dates = sheet.locator('input[type="date"]');
      if (await dates.count() !== 1) checks.push("Expected exactly one destination row initially");
      if (await dates.first().inputValue()) checks.push("Initial destination date was preselected");
      if (!(await sheet.getByRole("button", { name: "Copy event", exact: true }).isDisabled())) checks.push("Copy event was enabled before a date was chosen");
      await measure("1-row", checks);
      const add = sheet.getByRole("button", { name: "Add another date" });
      await add.click();
      await add.click();
      const rowChecks = [];
      if (await dates.count() !== 3) rowChecks.push("Add another date did not create independent rows");
      if (await sheet.locator('input[type="time"]').count() !== 6) rowChecks.push("Each row needs its own start and end time");
      await dates.nth(0).fill("2030-11-05");
      await dates.nth(1).fill("2030-11-06");
      await dates.nth(2).fill("2030-11-07");
      if (!(await sheet.getByRole("button", { name: "Copy event (3)" }).isEnabled())) rowChecks.push("Copy event (3) was not enabled for three valid rows");
      await measure("3-rows", rowChecks, { scrollToEnd: true });
      await dates.nth(1).fill("2030-11-05");
      await sheet.locator('input[type="time"]').nth(1).fill("08:00");
      const errorChecks = [];
      if (await sheet.getByRole("alert").count() !== 2) errorChecks.push("Expected duplicate-date and invalid-time messages");
      await measure("3-rows-errors", errorChecks, { scrollToEnd: true });
    },
  },
  {
    fixture: "copy-event-all-day",
    async run(page, measure) {
      const checks = [];
      if (await page.locator('.bottom-sheet input[type="time"]').count() !== 0) checks.push("All-day copy should not offer times");
      await measure("1-row", checks);
    },
  },
  { fixture: "copy-event-error", async run(page, measure) { await measure("error", []); } },
  { fixture: "primitives", async run(page, measure) { await measure("primitives", [], { scrollToEnd: true }); } },
  ...[["compact", 450], ["standard", 660]].map(([size, most]) => ({
    fixture: `sheet-${size}`,
    async run(page, measure, profile) {
      const width = (await page.locator(".bottom-sheet").boundingBox()).width;
      const room = profile.width - (profile.insets.left ?? 0) - (profile.insets.right ?? 0);
      // A phone on its side keeps the released 720px sheet.
      const expected = Math.min(room, profile.height <= 520 ? 720 : most);
      await measure(size, Math.abs(width - expected) < 1 ? [] : [`The sheet is ${width}px wide, not ${expected}px`]);
    },
  })),
  { fixture: "legacy-sheet", async run(page, measure) { await measure("no-footer", []); } },
];

const url = await bundle();
const browser = await chromium.launch();
const results = [];
for (const profile of PROFILES) {
  for (const scenario of SCENARIOS) {
    if (profile.only && profile.only !== scenario.fixture) continue;
    const page = await browser.newPage({ viewport: { width: profile.width, height: profile.height } });
    await page.goto(`${url}#${scenario.fixture}`);
    await page.locator("#insets").evaluate((style, css) => { style.textContent = css; }, insetCss(profile.insets));
    await page.locator(".bottom-sheet").waitFor();
    const measure = async (state, checks, { scrollToEnd = false } = {}) => {
      if (profile.keyboard) {
        await page.evaluate((height) => window.simulateKeyboard(height), profile.keyboard);
        const followed = await page.locator(".sheet-backdrop.sheet-follows-visual-viewport").count();
        if (!followed) checks = [...checks, "Sheet did not follow the keyboard-reduced visual viewport"];
      }
      const layout = await inspect(page, profile);
      if (scrollToEnd) await page.locator(".sheet-content").evaluate((element) => { element.scrollTop = element.scrollHeight; });
      const screenshot = `${scenario.fixture}-${state}-${profile.name}.png`;
      await page.screenshot({ path: path.join(outputDir, screenshot) });
      results.push({ fixture: scenario.fixture, state, profile: profile.name, checks, issues: layout.issues, advisories: layout.advisories, metrics: layout.metrics, screenshot });
    };
    await scenario.run(page, measure, profile);
    await page.close();
  }
}
// Inspector self-tests: small static pages with a known answer, proving the
// input-adornment allowance is narrow. A marked adornment may overlap only
// its own input, and only when it is contained, padded for, keyboard
// reachable and correctly named; every other overlap must still fail.
const field = (inputAttributes, buttonAttributes, { padding = 52, buttonStyle = "" } = {}) => `
  <div class="wrap" style="position:relative;width:300px">
    <input ${inputAttributes} style="box-sizing:border-box;width:300px;height:50px;padding:0 ${padding}px 0 12px;border:1px solid #999;font:16px sans-serif">
    <button type="button" ${buttonAttributes} style="position:absolute;right:3px;top:3px;width:44px;height:44px;padding:0;border:0;${buttonStyle}">·</button>
  </div>`;
const anchored = (panelStyle, outerStyle = "") => `
  <div style="width:300px;${outerStyle}"><div style="position:relative;height:40px">
    <input role="combobox" style="box-sizing:border-box;display:block;width:300px;height:40px">
    <div data-anchored-panel style="position:absolute;left:0;right:0;height:80px;background:#fff;${panelStyle}"><button type="button" style="width:200px;height:60px">Option</button></div>
  </div><input style="box-sizing:border-box;margin-top:20px;width:300px;height:40px"></div>`;
const ADORNED = 'data-input-adornment="password-visibility" aria-controls="pw"';
const INSPECTOR_SELF_TESTS = [
  { name: "marked password toggle over its own padded input passes", html: field('id="pw" type="password"', `${ADORNED} aria-label="Show password"`), expect: [] },
  { name: "the same toggle shown as Hide password while the password is visible passes", html: field('id="pw" type="text"', `${ADORNED} aria-label="Hide password"`), expect: [] },
  { name: "the same overlap without the marker still fails", html: field('id="pw" type="password"', 'aria-label="Show password"'), expect: ["control-overlap"] },
  { name: "a marker naming a different input still fails", html: `${field('id="pw" type="password"', 'data-input-adornment="password-visibility" aria-controls="other" aria-label="Show password"')}<input id="other" style="margin-top:80px">`, expect: ["control-overlap"] },
  { name: "a marked toggle that also overlaps an unrelated control still fails", html: field('id="pw" type="password"', `${ADORNED} aria-label="Show password"`).replace("</div>", '<button type="button" style="position:absolute;right:20px;top:10px;width:60px;height:30px">Other</button></div>'), expect: ["control-overlap"] },
  { name: "text that can run under the toggle fails", html: field('id="pw" type="password"', `${ADORNED} aria-label="Show password"`, { padding: 12 }), expect: ["input-adornment"] },
  { name: "a toggle outside its input's wrapper fails", html: field('id="pw" type="password"', `${ADORNED} aria-label="Show password"`, { buttonStyle: "right:-30px;" }), expect: ["input-adornment"] },
  { name: "a toggle removed from the keyboard order fails", html: field('id="pw" type="password"', `${ADORNED} tabindex="-1" aria-label="Show password"`), expect: ["input-adornment"] },
  { name: "a toggle whose name does not match the field's state fails", html: field('id="pw" type="password"', `${ADORNED} aria-label="Hide password"`), expect: ["input-adornment"] },
  { name: "two plain overlapping inputs still fail", html: '<div style="position:relative"><input style="position:absolute;left:0;top:0;width:200px;height:40px"><input style="position:absolute;left:100px;top:10px;width:200px;height:40px"></div>', expect: ["control-overlap"] },
  // Anchored panels may cover neighbouring fields, never their own input, and
  // must be attached, as wide as the input and uncut.
  { name: "an attached anchored panel over the next field passes", html: anchored("top:46px"), expect: [] },
  { name: "the same panel without the marker still fails", html: anchored("top:46px").replace("data-anchored-panel", ""), expect: ["control-overlap"] },
  { name: "an anchored panel over its own input fails", html: anchored("top:20px"), expect: ["anchored-panel"] },
  { name: "an anchored panel away from its input fails", html: anchored("top:90px"), expect: ["anchored-panel"] },
  { name: "an anchored panel cut off by its scroller fails", html: anchored("top:46px", "height:90px;overflow:auto"), expect: ["anchored-panel"] },
  // Focus zoom: on for touch profiles only, and only for text controls.
  { name: "a 15px select fails the focus-zoom check on a touch profile", html: '<select style="font-size:15px"><option>All meals</option></select>', options: { minimumControlFontSize: 16 }, expect: ["focus-zoom"] },
  { name: "16px text controls and small checkboxes pass the focus-zoom check", html: '<input style="font-size:16px"><textarea style="font-size:16px"></textarea><input type="checkbox" style="font-size:10px">', options: { minimumControlFontSize: 16 }, expect: [] },
  { name: "a known focus-zoom defect is an advisory, not a pass or a failure", html: '<label class="calendar-selector"><select style="font-size:12px"><option>Everyone</option></select></label>', options: { minimumControlFontSize: 16, knownFocusZoom: [".calendar-selector select"] }, expect: [], expectAdvisories: ["focus-zoom-known"] },
];
const selfTestResults = [];
const selfTestPage = await browser.newPage({ viewport: { width: 400, height: 300 } });
for (const test of INSPECTOR_SELF_TESTS) {
  await selfTestPage.setContent(`<!doctype html><html><body style="margin:20px">${test.html}</body></html>`);
  const report = await selfTestPage.evaluate(inspectLayoutInPage, test.options ?? {});
  const kinds = [...new Set(report.issues.map((issue) => issue.kind))].sort();
  const advisoryKinds = [...new Set(report.advisories.map((issue) => issue.kind))].filter((kind) => kind.startsWith("focus-zoom")).sort();
  const passed = JSON.stringify(kinds) === JSON.stringify([...test.expect].sort())
    && JSON.stringify(advisoryKinds) === JSON.stringify([...(test.expectAdvisories ?? [])].sort());
  selfTestResults.push({ name: test.name, passed, expected: test.expect, actual: kinds, advisories: advisoryKinds, issues: report.issues });
}
await browser.close();
const selfTestFailures = selfTestResults.filter((test) => !test.passed);
await fs.writeFile(path.join(outputDir, "inspector-self-tests.json"), JSON.stringify(selfTestResults, null, 2));

const failures = results.filter((result) => result.checks.length || result.issues.length);
await fs.writeFile(path.join(outputDir, "results.json"), JSON.stringify(results, null, 2));
const escape = (value) => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;");
const rows = results.map((result) => `<tr class="${result.checks.length || result.issues.length ? "fail" : "pass"}"><td>${escape(result.fixture)}</td><td>${escape(result.state)}</td><td>${escape(result.profile)}</td><td>${[...result.checks, ...result.issues.map((issue) => `${issue.kind}: ${issue.element} ${issue.message}`)].map(escape).join("<br>") || "PASS"}</td><td><img src="${result.screenshot}" loading="lazy"></td></tr>`).join("");
await fs.writeFile(path.join(outputDir, "index.html"), `<!doctype html><meta charset="utf-8"><title>Form layout harness</title><style>body{font:14px system-ui;margin:24px}td{border:1px solid #ccc;padding:6px;vertical-align:top}.pass{background:#edf7ed}.fail{background:#fff0ed}img{max-width:280px;max-height:420px}</style><h1>Form layout harness</h1><p>${results.length} states, ${failures.length} failing. Chromium only; safe areas simulated; not device evidence.</p><table>${rows}</table>`);

const summary = new Map();
for (const result of results) {
  const key = `${result.fixture}/${result.state}`;
  const entry = summary.get(key) ?? { pass: 0, fail: [] };
  if (result.checks.length || result.issues.length) entry.fail.push(`${result.profile} (${[...result.checks, ...new Set(result.issues.map((issue) => issue.kind))].join(", ")})`);
  else entry.pass += 1;
  summary.set(key, entry);
}
for (const [key, entry] of summary) console.log(`${key.padEnd(34)} pass ${entry.pass}/${entry.pass + entry.fail.length}${entry.fail.length ? `  FAIL: ${entry.fail.join("; ")}` : ""}`);
for (const test of selfTestFailures) console.log(`inspector self-test FAIL: ${test.name} (expected ${JSON.stringify(test.expected)}, got ${JSON.stringify(test.actual)})`);
console.log(`\n${results.length} states, ${failures.length} failing. Report: ${path.join(outputDir, "index.html")}`);
console.log(`${selfTestResults.length} inspector self-tests, ${selfTestFailures.length} failing.`);
process.exitCode = failures.length || selfTestFailures.length ? 1 : 0;
