import { expect, test, type Page, type Route } from "@playwright/test";

// The Calendar location suggestions on the real Calendar page, with every API
// answer mocked (docs/architecture/location-services.md §21.18): the floating
// panel stays visible and usable above a simulated on-screen keyboard, opens
// whichever way there is room, and never sends a search by moving.
// The keyboard is simulated through the visual viewport; this is not evidence
// of behaviour on a physical device.

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

const OSM = [{ text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" }];
const GB = { code: "GB", name: "United Kingdom" };
const USER = {
  id: "u1", email: "megan@example.com", display_name: "Megan", email_verified: true, birth_month: null,
  birth_day: null, birth_year: null, avatar_version: null, principal_type: "adult",
};
const HOME = {
  id: "home-1", name: "Test Home", role: "owner", relationship: "home_admin", permission_profile: "full",
  capabilities: ["members.invite", "calendar.create", "calendar.edit_all", "calendar.delete"],
  member_count: 1, child_login_code: "ABC123",
};
const usage = { count: 1, limit: null, over_limit: false };

function place(index: number) {
  return {
    reference: `ref-${index}`,
    name: `Riverside Community Leisure Centre ${index}`,
    address: `${index} Long Meadow Lane, Little Hadham, Hertfordshire SG11 2AB, United Kingdom`,
    country: "United Kingdom", precision: index === 5 ? "approximate" : "exact", latitude: 53.8, longitude: -1.55,
  };
}

type Outcome = "results" | "none" | "unavailable";

async function mock(page: Page, { theme = "classic", outcome = "results" as Outcome, members = [] as Record<string, unknown>[] } = {}) {
  const searches: URL[] = [];
  const bodies: Record<string, unknown>[] = [];
  const saved: Record<string, unknown>[] = [];
  const at = new Date();
  at.setUTCHours(12, 0, 0, 0);
  const event = {
    occurrence_id: "occ-1", event_id: "occ-1", calendar_id: "cal-1", title: "Swimming lesson",
    start_at: at.toISOString(), end_at: new Date(at.getTime() + 3_600_000).toISOString(), is_all_day: false,
    timezone: "UTC", description: null, location_text: null, label: null, calendar_color: "teal", member_ids: [],
    recurrence: "none", reminder_minutes: null, created_by: "u1", updated_at: at.toISOString(),
  };
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/v1/, "");
    if (path === "/users/me") return json(route, USER);
    if (path === "/users/me/appearance") {
      return json(route, {
        seasonal_themes_enabled: true, seasonal_themes_entitled: true, selected_theme: theme, effective_theme: theme,
        themes: [], evaluated_at: new Date().toISOString(), valid_until: new Date(Date.now() + 600_000).toISOString(),
        timezone: "UTC", activation: theme === "classic" ? null : "selection", welcome: null,
      });
    }
    if (path === "/legal/status") return json(route, { action_required: false, documents: [], children: [], child_self: null });
    if (path === "/groups") return json(route, [HOME]);
    if (path === "/groups/home-1/billing") {
      return json(route, {
        stored_plan: "family", effective_plan: "family", family_access: true, can_manage_billing: true,
        calendar_usage: usage, category_usage: usage, member_usage: usage, nudges_enabled: true, meals_enabled: true,
        wishlists_enabled: true, lists_enabled: true, budget_enabled: false, driveway_enabled: false, shared_events_enabled: true,
      });
    }
    if (path === "/features/home-1") {
      return json(route, { features: ["calendar", "location_search", "app_themes"].map((feature) => ({ feature, enabled: true })) });
    }
    if (path === "/groups/home-1/members" && members.length) return json(route, members);
    if (path === "/notifications/unread-count") return json(route, { unread_count: 0 });
    if (path.endsWith("/locations/availability")) {
      return json(route, {
        available: true, min_query_length: 3, debounce_ms: 100, max_results: 5, max_results_expanded: 15,
        preferred_country: GB, previous_locations: true, coverage: "worldwide", attribution: OSM,
      });
    }
    if (path.endsWith("/locations/previous")) {
      return json(route, { items: [{ kind: "manual", label: "Grandma's house", name: null, address: null, source_event_id: "e1", source_exception_id: null }] });
    }
    if (path.endsWith("/locations/search")) {
      searches.push(url);
      const body = (route.request().postDataJSON() ?? {}) as Record<string, unknown>;
      bodies.push(body);
      if (outcome === "unavailable") return json(route, { detail: "unavailable" }, 503);
      const count = outcome === "none" ? 0 : body.expanded ? 15 : 5;
      return json(route, {
        state: count ? "ok" : "no_results", results: Array.from({ length: count }, (_, index) => place(index + 1)),
        attribution: OSM, retry_after: null, more_available: count === 5, country: GB,
      });
    }
    if (/\/events\/occ-1\/detail|\/events\/occ-1$/.test(path)) {
      return json(route, { event: null, activity: [], history: { status: "never_edited", created_by_display_name: "Megan", created_at: at.toISOString(), last_edited_by_display_name: null, last_edited_at: null } });
    }
    if (path.endsWith("/suggestions")) return json(route, { items: [] });
    if (path === "/homes/home-1/events" && route.request().method() === "POST") {
      saved.push(route.request().postDataJSON() as Record<string, unknown>);
      return json(route, event, 201);
    }
    if (path.endsWith("/events")) return json(route, { items: [event] });
    if (path.endsWith("/calendars")) return json(route, { items: [{ id: "cal-1", name: "Home", is_primary: true, timezone: "UTC" }], personal_calendar: null });
    if (path.endsWith("/members") || path.endsWith("/labels") || path.endsWith("/event-labels")) return json(route, []);
    return json(route, { items: [] });
  });
  return { searches, bodies, saved };
}

async function keyboard(page: Page, height: number) {
  await page.evaluate((keys) => {
    const viewport = window.visualViewport!;
    Object.defineProperty(viewport, "height", { configurable: true, get: () => window.innerHeight - keys });
    viewport.dispatchEvent(new Event("resize"));
    document.getElementById("simulated-keyboard")?.remove();
    if (!keys) return;
    const drawn = document.createElement("div");
    drawn.id = "simulated-keyboard";
    drawn.textContent = "Simulated keyboard";
    drawn.style.cssText = `position:fixed;inset:auto 0 0;height:${keys}px;background:#c9ccd3;z-index:99999;display:grid;place-items:center;font:600 14px system-ui;color:#555`;
    document.body.append(drawn);
  }, height);
}

async function openAdd(page: Page) {
  await page.goto("/calendar");
  await page.getByRole("button", { name: "Add calendar event" }).first().click();
  return page.getByRole("dialog", { name: "Add event" });
}

const panelOf = (page: Page) => page.locator(".location-field-search");

/** The panel is whole: inside the sheet's body, above the keyboard, and not over its own input. */
async function expectPanelUsable(page: Page) {
  const state = await page.evaluate(() => {
    const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
    const panel = box(".location-field-search");
    const input = box(".location-field-input > input");
    const body = box(".sheet-content");
    const bottom = Math.min(body.bottom, window.visualViewport!.height);
    return {
      whole: panel.top >= body.top - 1 && panel.bottom <= bottom + 1,
      input: input.top >= body.top - 1 && input.bottom <= bottom + 1,
      apart: panel.bottom <= input.top || panel.top >= input.bottom,
      sameWidth: Math.abs(panel.width - input.width) < 1,
      noSidewaysScroll: document.documentElement.scrollWidth <= window.innerWidth,
    };
  });
  expect(state).toEqual({ whole: true, input: true, apart: true, sameWidth: true, noSidewaysScroll: true });
}

const DEVICES = [
  { name: "320x568", width: 320, height: 568, keys: 253 },
  { name: "375x667", width: 375, height: 667, keys: 260 },
  { name: "393x852", width: 393, height: 852, keys: 336 },
  { name: "android-412x915", width: 412, height: 915, keys: 320 },
  { name: "landscape-667x375", width: 667, height: 375, keys: 206 },
  { name: "duo-outer-512x740", width: 512, height: 740, keys: 300 },
  { name: "duo-inner-900x740", width: 900, height: 740, keys: 330 },
  { name: "tablet-768x1024", width: 768, height: 1024, keys: 0 },
  { name: "desktop-1440x900", width: 1440, height: 900, keys: 0 },
];

for (const theme of ["classic", "christmas"]) {
  test.describe(`Location suggestions, ${theme}`, () => {
    for (const device of DEVICES) {
      test(`visible and selectable while adding an event at ${device.name}`, async ({ page }) => {
        await page.setViewportSize({ width: device.width, height: device.height });
        const { searches } = await mock(page, { theme });
        const sheet = await openAdd(page);
        const input = sheet.getByRole("combobox", { name: "Location" });
        await input.click();
        if (device.keys) await keyboard(page, device.keys);
        await expect(panelOf(page).getByText(/private place search/)).toBeVisible();
        expect(searches).toHaveLength(0);
        await input.pressSequentially("river");
        const option = sheet.getByRole("option", { name: /Leisure Centre 1\b/ });
        await expect(option).toBeVisible();
        await expectPanelUsable(page);
        await page.screenshot({ path: `test-results/location-panel/${theme}-${device.name}-${test.info().project.name}.png` });
        const sent = searches.length;
        if (device.keys) {
          await keyboard(page, 0);
          await expectPanelUsable(page);
          await keyboard(page, device.keys);
          await expectPanelUsable(page);
        }
        await option.click();
        await expect(input).toHaveValue("Riverside Community Leisure Centre 1");
        await expect(panelOf(page)).toHaveCount(0);
        await keyboard(page, 0);
        await expect(sheet.getByRole("button", { name: "Save event" })).toBeVisible();
        await page.waitForTimeout(400);
        expect(searches).toHaveLength(sent);
      });
    }
  });
}

test("editing an event: rotation, then Show more places with results that scroll on their own", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const { bodies } = await mock(page);
  await page.goto("/calendar");
  await page.getByText("Swimming lesson").first().click();
  const open = page.getByRole("dialog").getByRole("button", { name: "Edit" });
  if (!(await open.isVisible())) await page.getByRole("dialog").getByRole("button", { name: /Swimming lesson/ }).click();
  await open.click();
  const sheet = page.getByRole("dialog", { name: "Edit event" });
  const input = sheet.getByRole("combobox", { name: "Location" });
  await input.click();
  await keyboard(page, 260);
  await input.pressSequentially("river");
  await expect(panelOf(page).getByRole("option")).toHaveCount(6);
  await expectPanelUsable(page);

  await page.setViewportSize({ width: 667, height: 375 });
  await keyboard(page, 206);
  await expectPanelUsable(page);
  await page.setViewportSize({ width: 375, height: 667 });
  await keyboard(page, 260);
  await expectPanelUsable(page);

  await sheet.getByRole("button", { name: "Show more places" }).click();
  await expect(panelOf(page).getByRole("option")).toHaveCount(16);
  await expectPanelUsable(page);
  expect(bodies.filter((body) => body.expanded)).toHaveLength(1);

  const scrolled = () => page.locator(".sheet-content").evaluate((element) => element.scrollTop);
  const before = await scrolled();
  await panelOf(page).evaluate((element) => { element.scrollTop = element.scrollHeight; });
  expect(await scrolled()).toBe(before);
  await expect(input).toHaveValue("river");
  await expect(input).toBeFocused();

  // The arrow keys bring each option into view without moving the sheet.
  for (let step = 0; step < 9; step += 1) await input.press("ArrowDown");
  await expect(panelOf(page).getByRole("option").nth(8)).toBeInViewport({ ratio: 0.9 });
  expect(await scrolled()).toBe(before);
  await input.press("Escape");
  await expect(panelOf(page)).toHaveCount(0);
  await expect(sheet).toBeVisible();
  await expect(input).toHaveValue("river");
});

for (const [outcome, message] of [["none", /No places found in United Kingdom/], ["unavailable", /isn't available right now/]] as const) {
  test(`says so above the keyboard when the outcome is: ${outcome}`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 568 });
    await mock(page, { outcome });
    const sheet = await openAdd(page);
    const input = sheet.getByRole("combobox", { name: "Location" });
    await input.click();
    await keyboard(page, 253);
    await input.pressSequentially("river");
    await expect(panelOf(page).getByText(message)).toBeInViewport();
    await expectPanelUsable(page);
    await expect(input).toHaveValue("river");
  });
}

test("the search country can be changed inside a short panel", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const { bodies } = await mock(page);
  const sheet = await openAdd(page);
  const input = sheet.getByRole("combobox", { name: "Location" });
  await input.click();
  await keyboard(page, 260);
  await input.pressSequentially("river");
  await expect(sheet.getByText("Searching in United Kingdom")).toBeAttached();
  await sheet.getByRole("button", { name: "Change", exact: true }).click();
  const country = sheet.getByRole("combobox", { name: "Search country for this event" });
  await expect(country).toBeInViewport();
  // Escape closes the country list, then the suggestions, never the sheet.
  await country.fill("ger");
  await country.press("Escape");
  await expect(sheet).toBeVisible();
  await expect(country).toBeVisible();
  await country.fill("franc");
  await page.screenshot({ path: `test-results/location-panel/country-${test.info().project.name}.png` });
  await sheet.getByRole("option", { name: "France", exact: true }).click();
  await expect.poll(() => bodies.at(-1)?.country_code).toBe("FR");
  await expect(input).toBeFocused();
  await expectPanelUsable(page);
});

// ------------------------------------------------------------------------
// The Owner-approved landscape exception: the header and the Save/Cancel
// footer give way only while suggestions are open without room, and return.

const LANDSCAPE = { width: 667, height: 375 };
const LANDSCAPE_KEYS = 206;

async function openLandscape(page: Page, outcome: Outcome = "results") {
  await page.setViewportSize(LANDSCAPE);
  const mocked = await mock(page, { outcome });
  const sheet = await openAdd(page);
  await sheet.getByRole("combobox", { name: "Title" }).fill("Unsaved draft");
  const input = sheet.getByRole("combobox", { name: "Location" });
  const header = page.locator(".bottom-sheet > header");
  const footer = page.locator(".bottom-sheet > .sheet-footer");
  await input.click();
  await expect(panelOf(page)).toBeVisible();
  // Landscape alone is not enough: with no keyboard there is room.
  await expect(header).toBeVisible();
  await expect(footer).toBeVisible();
  await keyboard(page, LANDSCAPE_KEYS);
  await input.pressSequentially("river");
  await expect(panelOf(page).getByRole("option").first().or(panelOf(page).getByRole("status"))).toHaveCount(outcome === "results" ? 2 : 1);
  await expect(header).toBeHidden();
  await expect(footer).toBeHidden();
  const expectRestored = async () => {
    await expect(header).toBeVisible();
    await expect(footer).toBeVisible();
    await expect(page.locator(".bottom-sheet")).not.toHaveAttribute("data-location-panel");
    await expect(sheet.getByRole("combobox", { name: "Title" })).toHaveValue("Unsaved draft");
  };
  return { ...mocked, sheet, input, expectRestored };
}

test.describe("landscape exception: the header and footer return when", () => {
  test("a location is selected", async ({ page }) => {
    const { input, expectRestored } = await openLandscape(page);
    await panelOf(page).getByRole("option").first().click();
    await expectRestored();
    await expect(input).toHaveValue("Grandma's house");
  });

  test("suggestions are hidden with the Hide button", async ({ page }) => {
    const { sheet, input, expectRestored } = await openLandscape(page);
    const hide = sheet.getByRole("button", { name: "Hide suggestions" });
    await expect(hide).toBeInViewport({ ratio: 1 });
    const box = (await hide.boundingBox())!;
    expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
    await hide.click();
    await expectRestored();
    await expect(input).toHaveValue("river");
  });

  test("suggestions are dismissed with Escape", async ({ page }) => {
    const { input, expectRestored } = await openLandscape(page);
    await input.press("Escape");
    await expectRestored();
    await expect(input).toHaveValue("river");
  });

  test("the keyboard closes", async ({ page }) => {
    const { input, expectRestored } = await openLandscape(page);
    await keyboard(page, 0);
    await expectRestored();
    await expect(input).toHaveValue("river");
  });

  test("focus leaves the location field", async ({ page }) => {
    const { input, expectRestored } = await openLandscape(page);
    await input.evaluate((element: HTMLElement) => element.blur());
    await expect(panelOf(page)).toHaveCount(0);
    await expectRestored();
    await expect(input).toHaveValue("river");
  });

  test("the device rotates to portrait with the keyboard still open", async ({ page }) => {
    const { input, expectRestored } = await openLandscape(page);
    await page.setViewportSize({ width: 375, height: 667 });
    await keyboard(page, 260);
    await expectRestored();
    await expectPanelUsable(page);
    await expect(input).toHaveValue("river");
  });

  test("the area outside the sheet is pressed, which keeps the draft open", async ({ page }) => {
    const { input, sheet, expectRestored } = await openLandscape(page);
    await page.mouse.click(LANDSCAPE.width / 2, 5);
    await expect(panelOf(page)).toHaveCount(0);
    await expectRestored();
    await expect(input).toHaveValue("river");
    // Only that press: the next one closes the sheet, as everywhere else.
    await keyboard(page, 0);
    await page.mouse.click(LANDSCAPE.width / 2, 5);
    await expect(sheet).toHaveCount(0);
  });
});

for (const outcome of ["results", "none", "unavailable"] as const) {
  test(`a typed location saves as typed without choosing (${outcome})`, async ({ page }) => {
    const { saved, sheet } = await openLandscape(page, outcome);
    await sheet.getByRole("button", { name: "Hide suggestions" }).click();
    await sheet.getByRole("button", { name: "Save event" }).click();
    await expect.poll(() => saved.length).toBe(1);
    expect(saved[0]).toMatchObject({ title: "Unsaved draft", location_text: "river" });
    expect(JSON.stringify(saved[0])).not.toContain("ref-");
  });
}

test("Save works in one press in portrait while suggestions are still open", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const { saved } = await mock(page);
  const sheet = await openAdd(page);
  await sheet.getByRole("combobox", { name: "Title" }).fill("Swimming");
  await sheet.getByRole("combobox", { name: "Location" }).click();
  await keyboard(page, 260);
  await sheet.getByRole("combobox", { name: "Location" }).pressSequentially("our usual spot");
  await expect(panelOf(page).getByRole("option").first()).toBeVisible();
  await sheet.getByRole("button", { name: "Save event" }).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]).toMatchObject({ location_text: "our usual spot" });
});

test("no other sheet gives way in landscape with the keyboard open", async ({ page }) => {
  await page.setViewportSize(LANDSCAPE);
  await mock(page);
  const sheet = await openAdd(page);
  await sheet.getByRole("combobox", { name: "Title" }).click();
  await keyboard(page, LANDSCAPE_KEYS);
  await expect(page.locator(".bottom-sheet > header")).toBeVisible();
  await expect(page.locator(".bottom-sheet > .sheet-footer")).toBeVisible();
  await expect(page.locator(".bottom-sheet")).not.toHaveAttribute("data-location-panel");
});

// ------------------------------------------------------------------------
// Release B.1.1 failed on a physical iPhone Duo although everything above
// passed: those tests measure against the same visual viewport the code reads,
// and their keyboard has no accessory bar. Here the keyboard and its bar are
// drawn separately from what the page is told, and everything is measured
// against what is drawn. The ways a WebView might misreport are assumptions,
// not recordings from a device. "Not at all" with a long form is the case that
// reproduces what the Owner saw (§21.19).

type Reported = "exactly" | "without the accessory bar" | "not at all" | "panned";
const BAR = 45;

async function iosKeyboard(page: Page, keys: number, reported: Reported) {
  await page.evaluate(async ({ keys: height, reported: how, bar }) => {
    const viewport = window.visualViewport!;
    const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
    const pan = how === "panned" ? 60 : 0;
    const define = (covered: number, offset: number) => {
      Object.defineProperty(viewport, "height", { configurable: true, get: () => window.innerHeight - covered });
      Object.defineProperty(viewport, "offsetTop", { configurable: true, get: () => offset });
    };
    const top = window.innerHeight - height - bar + pan;
    const drawn = document.createElement("div");
    drawn.id = "true-keyboard";
    drawn.dataset.top = String(top);
    drawn.dataset.pan = String(pan);
    drawn.style.cssText = `position:fixed;inset:${top}px 0 0;background:linear-gradient(#8e9bb3 ${bar}px,#c9ccd3 0);z-index:99999;pointer-events:none`;
    document.body.append(drawn);
    if (how !== "not at all") {
      const covered = height + (how === "without the accessory bar" ? 0 : bar);
      // The keyboard slides up: several reports, the last one final.
      for (const part of [0.3, 0.7, 1]) {
        define(covered * part, pan * part);
        viewport.dispatchEvent(new Event("resize"));
        if (pan) viewport.dispatchEvent(new Event("scroll"));
        await frame();
      }
    }
    // iOS scrolls the focused field clear of the keyboard itself.
    const field = document.activeElement!;
    const body = field.closest(".sheet-content")!;
    const hidden = () => Math.max(0, field.getBoundingClientRect().bottom - (top - 12));
    body.scrollTop += hidden();
    // Whatever the form cannot scroll, iOS makes up by moving the whole page.
    const moved = how === "not at all" ? hidden() : 0;
    drawn.dataset.top = String(top + moved);
    drawn.dataset.pan = String(pan + moved);
    drawn.style.top = `${top + moved}px`;
    await frame();
    await frame();
  }, { keys, reported, bar: BAR });
}

async function expectClearOfKeyboard(page: Page) {
  const state = await page.evaluate(() => {
    const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
    const keyboardBox = document.getElementById("true-keyboard")!;
    const keys = Number(keyboardBox.dataset.top);
    const panel = box(".location-field-search");
    const input = box(".location-field-input > input");
    const header = document.querySelector(".bottom-sheet > header")!.getBoundingClientRect();
    const footer = document.querySelector(".bottom-sheet > .sheet-footer")!.getBoundingClientRect();
    const ceiling = Math.max(Number(keyboardBox.dataset.pan), header.bottom);
    const floor = Math.min(keys, footer.height ? footer.top : keys);
    return {
      opensUp: panel.bottom <= input.top,
      panelClear: panel.top >= ceiling - 1 && panel.bottom <= floor + 1,
      inputClear: input.top >= ceiling - 1 && input.bottom <= floor + 1,
      usable: panel.height >= 84,
      tappable: [...document.querySelectorAll(".location-field-search [role=option]")].some((option) => {
        const at = option.getBoundingClientRect();
        const hit = document.elementFromPoint(at.left + at.width / 2, at.top + 22);
        return at.top + 44 <= floor && Boolean(hit && option.contains(hit));
      }),
    };
  });
  expect(state).toEqual({ opensUp: true, panelClear: true, inputClear: true, usable: true, tappable: true });
}

async function openEdit(page: Page) {
  await page.goto("/calendar");
  await page.getByText("Swimming lesson").first().click();
  const edit = page.getByRole("dialog").getByRole("button", { name: "Edit" });
  if (!(await edit.isVisible())) await page.getByRole("dialog").getByRole("button", { name: /Swimming lesson/ }).click();
  await edit.click();
  return page.getByRole("dialog", { name: "Edit event" });
}

const TOUCH_SCREENS = [
  { name: "iphone-375x667", width: 375, height: 667, keys: 215 },
  { name: "iphone-393x852", width: 393, height: 852, keys: 291 },
  { name: "duo-outer-512x740", width: 512, height: 740, keys: 255 },
  { name: "duo-inner-900x740", width: 900, height: 740, keys: 290 },
];

const WRONG = [
  "no touch screen is detected and the keyboard is not reported",
  "no touch screen is detected and only a small part of the keyboard is reported",
  "a wrong page offset is reported, without a keyboard",
  "the device scrolls the field to the top of the sheet",
] as const;

/** `matchMedia` denies a touch screen. A screen too wide to count as a phone
 *  then has only the native app to go by. */
async function hideTouchScreen(page: Page, native: boolean) {
  await page.evaluate((isNative) => {
    const real = window.matchMedia.bind(window);
    window.matchMedia = (query) => real(query.includes("coarse") ? "not all" : query);
    if (!isNative) return;
    const runtime = (window as unknown as { Capacitor: { isNativePlatform: () => boolean } }).Capacitor;
    runtime.isNativePlatform = () => true;
  }, native);
}

test.describe("with an iOS keyboard and accessory bar, suggestions open upwards and stay clear", () => {
  test.use({ hasTouch: true, isMobile: true });
  for (const screen of TOUCH_SCREENS) {
    for (const reported of ["exactly", "without the accessory bar", "not at all", "panned"] as const) {
      for (const editor of ["Add", "Edit"] as const) {
        for (const form of ["short form", "long form", "long form, already scrolled"] as const) {
          test(`${editor} event, ${screen.name}, ${form}, viewport reported ${reported}`, async ({ page }) => {
            await page.setViewportSize({ width: screen.width, height: screen.height });
            await mock(page);
            const sheet = editor === "Add" ? await openAdd(page) : await openEdit(page);
            const input = sheet.getByRole("combobox", { name: "Location" });
            const body = page.locator(".sheet-content");
            if (form !== "short form") {
              await page.locator("details.event-advanced").evaluate((details: HTMLDetailsElement) => { details.open = true; });
            }
            if (form === "long form, already scrolled") {
              await body.evaluate((element) => {
                const field = element.querySelector(".location-field-input")!.getBoundingClientRect();
                element.scrollTop += field.top - element.getBoundingClientRect().top - 10;
              });
            }
            const below = () => body.evaluate((element) =>
              element.querySelector("details")!.getBoundingClientRect().top - element.getBoundingClientRect().top + element.scrollTop);
            const resting = await below();
            await input.tap();
            await iosKeyboard(page, screen.keys, reported);
            await input.pressSequentially("river");
            await expect(panelOf(page).getByRole("option")).toHaveCount(6);
            await page.screenshot({ path: `test-results/location-panel/ios-${editor}-${screen.name}-${form}-${reported}-${test.info().project.name}.png`.replaceAll(/[ ,]+/g, "-") });
            await expectClearOfKeyboard(page);
            // It floats over the fields before it, and pushes nothing down.
            expect(Math.abs((await below()) - resting)).toBeLessThanOrEqual(1);
            await expect(input).toBeFocused();
            await sheet.getByRole("button", { name: "Hide suggestions" }).tap();
            await expect(panelOf(page)).toHaveCount(0);
            await expect(input).toHaveValue("river");
          });
        }
      }
    }
  }

  // The second physical failure (§21.20): opening upwards still depended on
  // one of two detections being right. Here they are wrong or missing, on a
  // form long enough to open downwards.
  for (const screen of TOUCH_SCREENS) {
    for (const editor of ["Add", "Edit"] as const) {
      for (const wrong of WRONG) {
        test(`${editor} event, ${screen.name}, opens upwards although ${wrong}`, async ({ page }) => {
          await page.setViewportSize({ width: screen.width, height: screen.height });
          await mock(page);
          const sheet = editor === "Add" ? await openAdd(page) : await openEdit(page);
          const input = sheet.getByRole("combobox", { name: "Location" });
          await page.locator("details.event-advanced").evaluate((details: HTMLDetailsElement) => { details.open = true; });
          if (wrong.includes("no touch screen")) await hideTouchScreen(page, screen.width > 800);
          await input.tap();
          await iosKeyboard(page, screen.keys, wrong.includes("the device scrolls") ? "exactly" : "not at all");
          await page.evaluate((how) => {
            const viewport = window.visualViewport!;
            const define = (name: string, value: number) => Object.defineProperty(viewport, name, { configurable: true, get: () => value });
            const field = document.activeElement!;
            const body = field.closest(".sheet-content")!;
            if (how.includes("only a small")) define("height", window.innerHeight - 90);
            if (how.includes("offset")) define("offsetTop", field.getBoundingClientRect().top - 40);
            viewport.dispatchEvent(new Event("resize"));
            viewport.dispatchEvent(new Event("scroll"));
            if (how.includes("the device scrolls")) {
              body.scrollTop += field.getBoundingClientRect().top - body.getBoundingClientRect().top - 10;
            }
          }, wrong);
          // Before anything is typed, as well as with results.
          await expect(panelOf(page)).toHaveAttribute("data-placement", "above");
          await input.pressSequentially("river");
          await expect(panelOf(page).getByRole("option")).toHaveCount(6);
          await expectClearOfKeyboard(page);
          await expect(input).toBeFocused();
          const scrolled = await panelOf(page).evaluate((element) => {
            const body = element.closest(".sheet-content")!;
            const before = body.scrollTop;
            element.scrollTop = element.scrollHeight;
            return { results: element.scrollTop > 0, sheet: body.scrollTop - before };
          });
          expect(scrolled).toEqual({ results: true, sheet: 0 });
        });
      }
    }
  }

  // Making room scrolls the form. It must settle at once, never take focus and
  // never fight the person's own scroll.
  for (const screen of TOUCH_SCREENS) {
    for (const reported of ["exactly", "not at all"] as const) {
      test(`the form settles and leaves a person's scroll alone, ${screen.name}, viewport reported ${reported}`, async ({ page }, info) => {
        await page.setViewportSize({ width: screen.width, height: screen.height });
        await mock(page);
        const sheet = await openAdd(page);
        const input = sheet.getByRole("combobox", { name: "Location" });
        const body = page.locator(".sheet-content");
        await page.locator("details.event-advanced").evaluate((details: HTMLDetailsElement) => { details.open = true; });
        // Room to drag into, however far down the form starts.
        await body.evaluate((element) => { (element.firstElementChild as HTMLElement).style.marginBottom = "600px"; });
        await input.tap();
        await iosKeyboard(page, screen.keys, reported);
        await input.evaluate((field) => {
          const content = field.closest(".sheet-content")!;
          const log = { blurs: 0, positions: [content.scrollTop] };
          (window as unknown as { scrollLog: typeof log }).scrollLog = log;
          field.addEventListener("blur", () => { log.blurs += 1; });
          const watch = () => {
            if (content.scrollTop !== log.positions.at(-1)) log.positions.push(content.scrollTop);
            requestAnimationFrame(watch);
          };
          watch();
        });
        const log = () => page.evaluate(() => (window as unknown as { scrollLog: { blurs: number; positions: number[] } }).scrollLog);
        const opened = (await log()).positions.length;

        // Typing, searching and results arriving: at most one move, then still.
        await input.pressSequentially("r");
        await page.waitForTimeout(100);
        const first = (await log()).positions.length;
        expect(first - opened).toBeLessThanOrEqual(1);
        await input.pressSequentially("iverside", { delay: 60 });
        await expect(panelOf(page).getByRole("option")).toHaveCount(6);
        await page.waitForTimeout(300);
        expect((await log()).positions).toHaveLength(first);

        // The person drags the form until the field is near the top.
        const distance = await body.evaluate((element) =>
          element.querySelector(".location-field-input")!.getBoundingClientRect().top - element.getBoundingClientRect().top - 20);
        const before = await body.evaluate((element) => element.scrollTop);
        if (info.project.name === "chromium") {
          const at = await body.evaluate((element) => {
            const box = element.getBoundingClientRect();
            // Beside the panel, in the form's own margin.
            return { x: box.left + 5, y: box.bottom - 20 };
          });
          const session = await page.context().newCDPSession(page);
          await session.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [at] });
          for (let moved = 10; moved <= distance; moved += 10) {
            await session.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: at.x, y: at.y - moved }] });
          }
          await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        } else {
          await body.evaluate((element, by) => {
            element.dispatchEvent(new Event("touchmove", { bubbles: true }));
            element.scrollTop += by;
          }, distance);
        }
        await page.waitForTimeout(400);
        const dragged = await body.evaluate((element) => element.scrollTop);
        expect(dragged - before).toBeGreaterThan(40);
        await page.waitForTimeout(400);
        expect(await body.evaluate((element) => element.scrollTop)).toBe(dragged);

        // Typing again brings the room back, once.
        const settled = (await log()).positions.length;
        await input.pressSequentially(" ce", { delay: 60 });
        await expect(panelOf(page)).toHaveAttribute("data-placement", "above");
        await page.waitForTimeout(400);
        expect((await log()).positions.length - settled).toBeLessThanOrEqual(1);
        expect((await log()).blurs).toBe(0);
        await expect(input).toBeFocused();
        await expect(input).toHaveValue("riverside ce");
      });
    }
  }

  // A mobile layout opens upwards with or without a keyboard. These are the
  // times there is none: a tablet with a physical keyboard, and one put away by itself.
  for (const tablet of [{ width: 768, height: 1024 }, { width: 1024, height: 768 }]) {
    for (const editor of ["Add", "Edit"] as const) {
      test(`${editor} event on a ${tablet.width}x${tablet.height} tablet with a physical keyboard`, async ({ page }) => {
        await page.setViewportSize(tablet);
        await mock(page);
        const sheet = editor === "Add" ? await openAdd(page) : await openEdit(page);
        const input = sheet.getByRole("combobox", { name: "Location" });
        await input.tap();
        await input.pressSequentially("river");
        await expect(panelOf(page).getByRole("option")).toHaveCount(6);
        await expectPanelUsable(page);
        expect((await panelOf(page).boundingBox())!.height).toBeGreaterThanOrEqual(200);
        await expect(page.locator(".bottom-sheet > header")).toBeVisible();
        await expect(sheet.getByRole("button", { name: /^Save/ })).toBeInViewport({ ratio: 1 });
        await input.press("ArrowDown");
        await input.press("Enter");
        await expect(panelOf(page)).toHaveCount(0);
        await expect(input).toHaveValue("Grandma's house");
      });
    }
  }

  for (const screen of [...TOUCH_SCREENS, { name: "tablet-768x1024", width: 768, height: 1024, keys: 300 }]) {
    test(`dismissing the keyboard keeps everything usable, ${screen.name}`, async ({ page }) => {
      await page.setViewportSize({ width: screen.width, height: screen.height });
      const { searches } = await mock(page);
      const sheet = await openAdd(page);
      await sheet.getByRole("combobox", { name: "Title" }).fill("Unsaved draft");
      const input = sheet.getByRole("combobox", { name: "Location" });
      await input.tap();
      await keyboard(page, screen.keys);
      await input.pressSequentially("river");
      await expect(panelOf(page).getByRole("option")).toHaveCount(6);
      const sent = searches.length;
      // Put away with the field still focused (Android, a tablet's hide key).
      await keyboard(page, 0);
      await expectPanelUsable(page);
      await expect(sheet.getByRole("button", { name: /^Save/ })).toBeInViewport({ ratio: 1 });
      // The iOS bar's Done button takes focus away, which closes the panel.
      await input.evaluate((element: HTMLElement) => element.blur());
      await expect(panelOf(page)).toHaveCount(0);
      await expect(input).toHaveValue("river");
      await expect(sheet.getByRole("combobox", { name: "Title" })).toHaveValue("Unsaved draft");
      expect(searches).toHaveLength(sent);
    });
  }

  test("the development readings show sizes only, never what was typed", async ({ page }) => {
    await page.setViewportSize({ width: 393, height: 852 });
    await page.addInitScript(() => localStorage.setItem("mykhaya.dev.keyboard-readings", "1"));
    await mock(page);
    const sheet = await openAdd(page);
    const input = sheet.getByRole("combobox", { name: "Location" });
    await input.tap();
    await iosKeyboard(page, 291, "exactly");
    await input.pressSequentially("river");
    await expect(panelOf(page).getByRole("option")).toHaveCount(6);
    const readings = page.locator("[data-keyboard-readings]");
    await expect(readings).toContainText(/visual 516 top 0/);
    // Clear of the status bar, so a screenshot shows every line.
    await page.addStyleTag({ content: ":root { --safe-top: 59px }" });
    expect((await readings.boundingBox())!.y).toBe(63);
    await page.addStyleTag({ content: ":root { --safe-top: 0px }" });
    await expect(readings).toContainText(/panel \d+-\d+ above/);
    await expect(readings).not.toContainText(/river|Grandma|Leisure|megan/i);
    // The text sizes follow the results in, and are kept apart from the inference.
    await expect(readings).toContainText(/name css 15\.0\/18\.8 drawn [\d.]+ box [\d.]+/);
    await expect(readings).toContainText(/detail css 12\.2\/15\.2 drawn [\d.]+ box [\d.]+/);
    await expect(readings).toContainText(/field css 16\.0/);
    await expect(readings).toContainText(/label css 13\.2/);
    await expect(readings).toContainText(/INFERRED[^]*(no enlargement seen|cannot tell here)/);
    await page.screenshot({ path: `test-results/location-panel/readings-${test.info().project.name}.png` });
    await sheet.getByRole("button", { name: "Hide suggestions" }).tap();
    await expect(readings).toHaveCount(0);
  });
});

// Compact rows (§21.21): more suggestions in the same room, by spacing alone.
test.describe("compact suggestion rows", () => {
  test.use({ hasTouch: true, isMobile: true });
  const ROOMS = [
    { name: "iphone-320x568", width: 320, height: 568, keys: 253, whole: 1 },
    { name: "iphone-375x667", width: 375, height: 667, keys: 260, whole: 3 },
    { name: "iphone-393x852", width: 393, height: 852, keys: 336, whole: 5 },
    { name: "android-412x915", width: 412, height: 915, keys: 320, whole: 6 },
    { name: "iphone-430x932", width: 430, height: 932, keys: 346, whole: 6 },
    { name: "duo-outer-512x740", width: 512, height: 740, keys: 300, whole: 4 },
    { name: "duo-inner-900x740", width: 900, height: 740, keys: 330, whole: 4 },
    { name: "android-tablet-800x1280", width: 800, height: 1280, keys: 400, whole: 6 },
    { name: "ipad-820x1180", width: 820, height: 1180, keys: 380, whole: 6 },
    { name: "ipad-1180x820", width: 1180, height: 820, keys: 430, whole: 3 },
  ];
  const rows = (page: Page) => panelOf(page).evaluate((panel) => {
    const view = panel.getBoundingClientRect();
    const size = (element: Element) => Number.parseFloat(getComputedStyle(element).fontSize);
    const options = [...panel.querySelectorAll("[role=option]")];
    const boxes = options.map((option) => option.getBoundingClientRect());
    return {
      whole: boxes.filter((box) => box.top >= view.top - 1 && box.bottom <= view.bottom + 1).length,
      shortest: Math.min(...boxes.map((box) => box.height)),
      name: size(options[1]!.querySelector("strong")!),
      detail: size(options[1]!.querySelector("span")!),
      root: size(document.documentElement),
      // Nothing is cut short, sideways or downwards.
      cut: options.some((option) => [option, ...option.querySelectorAll("*:not(svg, svg *)")].some((element) =>
        element.scrollWidth > element.clientWidth + 1 || element.scrollHeight > element.clientHeight + 1)),
    };
  });

  for (const room of ROOMS) {
    for (const enlarged of [false, true]) {
      test(`${room.name}${enlarged ? ", text enlarged to 150%" : ""}`, async ({ page }) => {
        await page.setViewportSize({ width: room.width, height: room.height });
        await mock(page);
        const sheet = await openAdd(page);
        if (enlarged) await page.addStyleTag({ content: "html { font-size: 22.5px }" });
        const input = sheet.getByRole("combobox", { name: "Location" });
        await input.tap();
        // Known limit, older than these rows (§21.21): at 320px with text at
        // 150%, the sheet's header and footer leave the panel no room above a
        // keyboard. There, only the state without one is checked.
        await keyboard(page, enlarged && room.width === 320 ? 0 : room.keys);
        await input.pressSequentially("river");
        await expect(panelOf(page).getByRole("option")).toHaveCount(6);
        await expect(panelOf(page)).toHaveAttribute("data-placement", "above");
        const found = await rows(page);
        expect(found.shortest).toBeGreaterThanOrEqual(44);
        expect(found.cut).toBe(false);
        // The shared text sizes, which follow the person's own.
        expect(found.name).toBeCloseTo(found.root, 1);
        expect(found.detail).toBeCloseTo(found.root * 0.8125, 1);
        expect(found.whole).toBeGreaterThanOrEqual(enlarged ? 1 : room.whole);
        await page.screenshot({ path: `test-results/location-panel/rows-${room.name}${enlarged ? "-enlarged" : ""}-${test.info().project.name}.png` });

        const panel = panelOf(page);
        await expect(panel.getByRole("group", { name: "Previously used" }).getByRole("option")).toHaveText(/Previously used · Typed location/);
        await expect(panel.getByRole("group", { name: "Suggested places" }).getByText("Approximate area")).toHaveCount(1);
        // Everything after the results can be scrolled to and tapped.
        for (const name of ["Show more places", "Change", "Type without suggestions"]) {
          const button = panel.getByRole("button", { name, exact: true });
          await button.evaluate((element) => {
            const view = element.closest("[data-anchored-panel]")!;
            view.scrollTop += element.getBoundingClientRect().top - view.getBoundingClientRect().top - 8;
          });
          expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
          await button.tap({ trial: true });
        }
        await panel.getByRole("button", { name: "Show more places" }).tap();
        await expect(panel.getByRole("option")).toHaveCount(16);
        await expect(input).toBeFocused();
      });
    }
  }
});

test.describe("a web view that enlarges text", () => {
  test.use({ hasTouch: true, isMobile: true });
  test("is reported by the development readings", async ({ page }, info) => {
    test.skip(info.project.name !== "chromium", "desktop WebKit does not adjust text");
    await page.addInitScript(() => localStorage.setItem("mykhaya.dev.keyboard-readings", "1"));
    await mock(page);
    const sheet = await openAdd(page);
    await page.addStyleTag({ content: "html { -webkit-text-size-adjust: 125% }" });
    await sheet.getByRole("combobox", { name: "Location" }).tap();
    await expect(page.locator("[data-keyboard-readings]")).toContainText(/panel x1\.25 page x1\.25\s*web view seems to enlarge text/);
  });
});

// The same switch, on the form itself (docs/design/responsive-forms.md): no
// keyboard and no suggestions needed.
test.describe("form readings", () => {
  test.use({ hasTouch: true, isMobile: true });
  const shown = (page: Page) => page.locator("[data-form-readings]");
  const SCREENS = [
    { name: "iphone-375x667", width: 375, height: 667 },
    { name: "iphone-393x852", width: 393, height: 852 },
    { name: "iphone-landscape-852x393", width: 852, height: 393 },
    { name: "duo-outer-512x740", width: 512, height: 740 },
    { name: "duo-inner-900x740", width: 900, height: 740 },
    { name: "ipad-820x1180", width: 820, height: 1180 },
    { name: "ipad-1180x820", width: 1180, height: 820 },
  ];
  const members = ["Megan", "Tom"].map((display_name, index) => ({
    user_id: `u${index + 1}`, display_name, role: "member", colour: "teal", avatar_version: null, principal_type: "adult",
  }));
  test.beforeEach(({ page }) => page.addInitScript(() => localStorage.setItem("mykhaya.dev.keyboard-readings", "1")));

  for (const screen of SCREENS) {
    test(`measure an open form with nothing focused, ${screen.name}`, async ({ page }) => {
      await page.setViewportSize({ width: screen.width, height: screen.height });
      await mock(page, { members });
      const sheet = await openAdd(page);
      await sheet.getByRole("combobox", { name: "Title" }).fill("Secret plan");
      await expect(shown(page)).toContainText(/title +w\d+ css 15\.8\/[\d.]+ drawn [\d.]+ box [\d.]+ x(0\.9[89]|1\.0[0-2])/);
      await expect(shown(page)).toContainText(/label +w\d+ css 13\.2\/[\d.]+ drawn [\d.]+ box [\d.]+ x(0\.9[89]|1\.0[0-2])/);
      for (const name of ["text", "date", "select"]) {
        await expect(shown(page)).toContainText(new RegExp(`${name} +w\\d+ css 16\\.0/[^ ]+ drawn - box [\\d.]+ inner [\\d.]+`));
      }
      for (const line of [/member +w\d+ css 13\.2/, /row +\d+x52/, /button +w\d+ css 15\.0/, /sheet \d+x\d+ body \d+x\d+ form \d+x\d+/, /shell /]) {
        await expect(shown(page)).toContainText(line);
      }
      await expect(shown(page)).toContainText(/INFERRED[^]*(no enlargement seen|cannot tell here)/);
      await expect(shown(page)).not.toContainText(/Secret|Megan|Tom|Home calendar/i);
      // Every line is on the screen, for a screenshot.
      const box = (await shown(page).boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(screen.width);
      expect(box.y + box.height).toBeLessThanOrEqual(screen.height);
      await page.screenshot({ path: `test-results/location-panel/form-readings-${screen.name}-${test.info().project.name}.png` });
      // The comparison can be tapped and hides none of the lines.
      const compare = (await page.locator("[data-compare-text]").boundingBox())!;
      expect(compare.height).toBeGreaterThanOrEqual(44);
      expect(compare.x >= box.x + box.width || compare.x + compare.width <= box.x || compare.y >= box.y + box.height).toBe(true);
      expect(compare.x).toBeGreaterThanOrEqual(0);
      expect(compare.y + compare.height).toBeLessThanOrEqual(screen.height);
      // It covers the Close button and must not block it.
      await sheet.getByRole("button", { name: "Close dialog" }).tap();
      await expect(shown(page)).toHaveCount(0);
      await expect(page.locator("[data-text-samples]")).toHaveCount(0);
    });
  }

  test("sit clear of the location readings, with the keyboard open", async ({ page }) => {
    for (const screen of [{ width: 393, height: 852 }, { width: 900, height: 740 }]) {
      await page.setViewportSize(screen);
      await mock(page);
      const sheet = await openAdd(page);
      await sheet.getByRole("combobox", { name: "Location" }).tap();
      await keyboard(page, 330);
      const location = page.locator("[data-keyboard-readings]");
      await expect(location).toBeVisible();
      await expect.poll(async () => {
        const [a, b] = [(await location.boundingBox())!, (await shown(page).boundingBox())!];
        return b.x >= a.x + a.width || b.y >= a.y + a.height;
      }).toBe(true);
      await expect(shown(page)).not.toContainText(/pixel ratio/);
    }
  });

  test("start when Edit opens a form", async ({ page }) => {
    await mock(page);
    await openEdit(page);
    await expect(shown(page)).toContainText(/title +w\d+/);
    await page.keyboard.press("Escape");
  });

  test("tell enlarged text from the size the app asked for", async ({ page }, info) => {
    test.skip(info.project.name !== "chromium", "desktop WebKit does not adjust text");
    await mock(page);
    await page.addInitScript(() => document.addEventListener("DOMContentLoaded", () => {
      document.documentElement.style.setProperty("-webkit-text-size-adjust", "125%");
    }));
    await openAdd(page);
    // Chromium reports the enlarged size as the computed one: 13.2px x 1.25.
    await expect(shown(page)).toContainText(/label +w\d+ css 16\.5/);
    await expect(shown(page)).toContainText(/sheet x1\.25 page x1\.25\s*web view seems to enlarge text/);
  });
});

// CP1 of docs/design/responsive-forms.md. Chromium enlarges text only when
// told to, so this proves the switch, not what an iPhone or iPad does.
test.describe("comparing text sizes", () => {
  test.use({ hasTouch: true, isMobile: true });
  const sizes = (page: Page) => page.evaluate(() => {
    const size = (selector: string) => Number.parseFloat(getComputedStyle(document.querySelector(selector)!).fontSize);
    return {
      root: size("html"), title: size("#sheet-title"), label: size(".form-field-label"),
      name: size("[data-anchored-panel] [role=option]:last-child strong"),
      detail: size("[data-anchored-panel] [role=option]:last-child span"),
    };
  });

  for (const screen of [{ width: 393, height: 852 }, { width: 951, height: 740 }]) {
    test(`keeps the draft, the focus and the suggestions, ${screen.width}x${screen.height}`, async ({ page }, info) => {
      await page.setViewportSize(screen);
      await page.addInitScript(() => localStorage.setItem("mykhaya.dev.keyboard-readings", "1"));
      const { searches } = await mock(page);
      const sheet = await openAdd(page);
      await page.addStyleTag({ content: "html { -webkit-text-size-adjust: 125% }" });
      await sheet.getByRole("combobox", { name: "Title" }).fill("My draft");
      const input = sheet.getByRole("combobox", { name: "Location" });
      await input.tap();
      await keyboard(page, 330);
      await input.pressSequentially("river");
      await expect(panelOf(page).getByRole("option")).toHaveCount(6);
      const before = await sizes(page);
      const searched = searches.length;
      const compare = page.locator("[data-compare-text]");
      await expect(compare).toHaveText("Compare text: off");

      await compare.tap();
      await expect(compare).toHaveText("Compare text: 100%");
      await expect(input).toBeFocused();
      await expect(input).toHaveValue("river");
      await expect(sheet.getByRole("combobox", { name: "Title" })).toHaveValue("My draft");
      await expect(panelOf(page).getByRole("option")).toHaveCount(6);
      if (info.project.name === "chromium") {
        for (const shown of ["[data-form-readings]", "[data-keyboard-readings]"]) {
          await expect(page.locator(shown)).toContainText(/text adjust 100%/);
          await expect(page.locator(shown)).toContainText(/(sheet|panel) x1\.00 page x1\.25/);
        }
        const during = await sizes(page);
        expect(during.title).toBeCloseTo(15.75, 1);
        expect(during.label).toBeCloseTo(13.2, 1);
        expect(during.name).toBeCloseTo(15, 1);
        expect(during.detail).toBeCloseTo(12.2, 1);
        expect(during.root).toBe(before.root);
      }
      await page.screenshot({ path: `test-results/location-panel/compare-${screen.width}-${info.project.name}.png` });

      await compare.tap();
      await expect(compare).toHaveText("Compare text: off");
      expect(await sizes(page)).toEqual(before);
      await expect(input).toBeFocused();
      expect(searches.length).toBe(searched);

      // Never carried over to the next form.
      await compare.tap();
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
      await expect(compare).toHaveCount(0);
    });
  }
});

// Looking must not change what is looked at.
test("the development readings leave the app's own text and layout as they were", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 740 });
  await mock(page);
  const look = async (on: boolean) => {
    // Before the sheet opens, which is when the form's readings start.
    await page.addInitScript((value) => {
      if (value) localStorage.setItem("mykhaya.dev.keyboard-readings", "1");
      else localStorage.removeItem("mykhaya.dev.keyboard-readings");
    }, on);
    const sheet = await openAdd(page);
    const input = sheet.getByRole("combobox", { name: "Location" });
    await input.click();
    await keyboard(page, 330);
    await input.pressSequentially("river");
    await expect(panelOf(page).getByRole("option")).toHaveCount(6);
    await expect(page.locator("[data-keyboard-readings]")).toHaveCount(on ? 1 : 0);
    await expect(page.locator("[data-form-readings]")).toHaveCount(on ? 1 : 0);
    return page.evaluate(() => ({
      page: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
      text: [document.documentElement, ...document.querySelectorAll(".bottom-sheet, .bottom-sheet *:not([data-text-samples], [data-text-samples] *)")].map((element) => {
        const style = getComputedStyle(element);
        const box = element.getBoundingClientRect();
        const adjust = style.getPropertyValue("-webkit-text-size-adjust");
        return [element.tagName, style.fontSize, style.lineHeight, adjust, box.top, box.width, box.height].join(" ");
      }),
    }));
  };
  const without = await look(false);
  expect(await look(true)).toEqual(without);
});

test("with a mouse and no keyboard, suggestions still open below when there is room", async ({ page }, info) => {
  test.skip(info.project.name === "mobile", "a touch screen");
  await page.setViewportSize({ width: 1440, height: 900 });
  await mock(page);
  const sheet = await openAdd(page);
  await page.locator("details.event-advanced").evaluate((details: HTMLDetailsElement) => { details.open = true; });
  await page.locator(".sheet-content").evaluate((element) => { element.scrollTop = element.scrollHeight; });
  await sheet.getByRole("combobox", { name: "Location" }).click();
  await expect(panelOf(page)).toHaveAttribute("data-placement", "below");
});
